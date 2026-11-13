#!/usr/bin/env python3
"""
Provider surface extraction, change classification, and version masking.

This is the engine behind the "one provider, many NetBox versions" strategy
described in design/version-compatibility.md. It does three jobs:

  surface    Reduce an extracted data model to the subset the provider actually
             exposes as Terraform schema. Most of what changes between NetBox
             patch releases is invisible to a provider (denormalised Django
             columns, help text, on_delete on private fields), and classifying
             changes before filtering produces a breaking-change signal that is
             mostly noise.

  classify   Compare two surfaces and bucket each difference by the semver bump
             it forces on the provider. A field that disappears breaks configs
             that set it; a field that appears does not. This is what decides
             the release type, rather than a human reading a changelog.

  mask       Fold every supported version's surface into one union schema plus
             per-element version intervals. The provider embeds the mask, reads
             the target's version at Configure time, and rejects elements that
             the target does not have. See ADR-2 in the design doc for why the
             schema has to be a union rather than one snapshot per version.

Enum constraints are keyed by the field that carries them, never by enum name.
The data model allocates enum names by traversal order, so an enum shared between
models can be called TunnelTerminationRoleEnum in one extraction and
VirtualCircuitTerminationRoleEnum in the next without anything having changed.
Field paths are stable; enum names are not.

Usage:
    python3 compat.py classify 4.6.2 4.6.3
    python3 compat.py chain
    python3 compat.py mask --out ../build/compat.json
"""

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

# A directory of <version>/<version>.yaml data models, one per NetBox version.
DEFAULT_MODELS_ROOT = Path(os.environ['NETBOX_DATA_MODELS']) if os.environ.get('NETBOX_DATA_MODELS') else None

# Severity buckets, ordered by the release they force.
BREAKING = 'breaking'
FEATURE = 'feature'
INTERNAL = 'internal'

SEVERITY_ORDER = (BREAKING, FEATURE, INTERNAL)

# Django keeps denormalised copies of related fields (_region, _site_group,
# _abs_length) so it can filter and sort without a join. The data model marks
# these db_only, but one (NetBoxPrefix._depth) is not, so the name prefix stays
# as a second check rather than being replaced by it.
INTERNAL_FIELD_PREFIX = '_'

# Set by NetBox on write and not accepted from a client.
SERVER_OWNED_FIELDS = frozenset({'created', 'last_updated'})

# How a practitioner removes a value they previously set. NetBox is not
# consistent about this -- description takes "" but not null, vrf takes null but
# not "", status takes neither -- and guessing wrong produces either a 400 or a
# silent no-op that Terraform reports as a permanent diff.
CLEAR_WITH_NULL = 'null'
CLEAR_WITH_EMPTY_STRING = 'empty_string'
CLEAR_UNSUPPORTED = 'unsupported'


def clear_semantics(field):
    """Return how this field's value can be cleared over the API."""

    if field.get('allow_null'):
        return CLEAR_WITH_NULL
    if field.get('allow_blank'):
        return CLEAR_WITH_EMPTY_STRING
    return CLEAR_UNSUPPORTED


def parse_version(version):
    return tuple(int(part) for part in version.split('.'))


def discover_versions(root=DEFAULT_MODELS_ROOT):
    versions = [path.name for path in root.iterdir() if path.is_dir()]
    return sorted(versions, key=parse_version)


def load_model(version, root=DEFAULT_MODELS_ROOT):
    path = root / version / f'{version}.yaml'
    if not path.exists():
        raise SystemExit(f'no extracted data model for {version} at {path}')
    with path.open() as handle:
        return yaml.safe_load(handle)


def surface(schema):
    """
    Project an extracted data model onto the provider's Terraform schema.

    Returns {model_name: {...}} where each field carries only the properties
    that change the generated schema. Anything omitted here is deliberately
    something the provider does not encode, so a change to it cannot break a
    practitioner's configuration.
    """

    enums = schema.get('enums') or {}
    result = {}

    for model_name, model in (schema.get('models') or {}).items():
        # api_managed defaults to True; False means NetBox exposes no writable
        # endpoint, so the model can back a data source but never a resource.
        api_managed = model.get('api_managed', True)
        fields = {}

        for field_name, field in (model.get('fields') or {}).items():
            # db_only means the column has no API representation at all, and 59
            # of them are not name-prefixed, so filtering on the prefix alone
            # would invent attributes NetBox rejects.
            if field.get('db_only') or field_name.startswith(INTERNAL_FIELD_PREFIX):
                continue

            field_type = field.get('type', '')
            entry = {
                'type': field_type,
                # The data model's contract: required defaults to True.
                'required': field.get('required', True),
                'read_only': bool(field.get('read_only', False))
                or field_name in SERVER_OWNED_FIELDS,
                # The API's name for the column where it differs, which is both
                # the wire name and the Terraform attribute name: the 97 models
                # storing custom_field_data all expose it as custom_fields.
                'api_name': field.get('api_name') or field_name,
                'clear_with': clear_semantics(field),
            }

            if field.get('max_length') is not None:
                entry['max_length'] = field['max_length']

            if field_type.startswith('enum:'):
                enum = enums.get(field_type[len('enum:') :]) or {}
                # A non-exhaustive enum can be extended by the deployment's
                # FIELD_CHOICES setting, so the provider must not emit a strict
                # one-of validator for it.
                entry['exhaustive'] = bool(enum.get('exhaustive', False))
                entry['values'] = sorted((enum.get('values') or {}).values(), key=str)

            fields[field_name] = entry

        # Fields the serializer accepts without a model column behind them. Cable
        # terminations live here, and so do Service.ports and protocol from 4.7,
        # which NetBox keeps accepting as derived fields after moving the data to
        # port_mappings. Leaving them out reports API removals that never happened.
        for field_name, spec in (model.get('api_only_fields') or {}).items():
            if field_name in fields:
                continue
            fields[field_name] = {
                # Typed from format 1.10.0; older baselines say only the kind.
                'type': spec.get('type') or f"api_only:{spec.get('kind', 'unresolved')}",
                'required': bool(spec.get('required', False)),
                # not_saved: nothing saves it, and a write that sets it fails.
                'read_only': spec.get('on_write') == 'not_saved',
                'api_name': field_name,
                'clear_with': CLEAR_UNSUPPORTED,
                'api_only': True,
            }

        # Fields responses carry and no write takes (format 1.16.0). A field
        # NetBox stops accepting writes to moves here from api_only_fields, as
        # Circuit.assignments and ModuleBay.installed_module did in 4.7.3;
        # leaving this out reports that move as a removal.
        for field_name, spec in (model.get('response_only_fields') or {}).items():
            if field_name in fields:
                continue
            fields[field_name] = {
                'type': spec.get('type', ''),
                'required': False,
                'read_only': True,
                'api_name': field_name,
                'clear_with': CLEAR_UNSUPPORTED,
                'api_only': True,
            }

        result[model_name] = {
            'api_managed': api_managed,
            'endpoint': model.get('endpoint'),
            'natural_key_fields': model.get('natural_key_fields') or [],
            'fields': fields,
        }

    return result


def classify(before, after):
    """Bucket every surface difference by the provider release it forces."""

    changes = []

    def record(severity, kind, path, detail=None):
        change = {'severity': severity, 'kind': kind, 'path': path}
        if detail:
            change['detail'] = detail
        changes.append(change)

    for model_name in sorted(set(after) - set(before)):
        record(FEATURE, 'model_added', model_name)

    for model_name in sorted(set(before) - set(after)):
        # State referencing this resource type can no longer be planned or
        # destroyed against the new target.
        record(BREAKING, 'model_removed', model_name)

    for model_name in sorted(set(before) & set(after)):
        old, new = before[model_name], after[model_name]

        if old['api_managed'] and not new['api_managed']:
            record(
                BREAKING,
                'model_became_read_only',
                model_name,
                'NetBox no longer exposes a writable endpoint',
            )
        elif not old['api_managed'] and new['api_managed']:
            record(FEATURE, 'model_became_writable', model_name)

        if old['endpoint'] != new['endpoint']:
            record(
                BREAKING,
                'endpoint_changed',
                model_name,
                f"{old['endpoint']} -> {new['endpoint']}",
            )

        if old['natural_key_fields'] != new['natural_key_fields']:
            # Import addresses and de-duplication both key off this.
            record(
                BREAKING,
                'natural_key_changed',
                model_name,
                f"{old['natural_key_fields']} -> {new['natural_key_fields']}",
            )

        old_fields, new_fields = old['fields'], new['fields']

        for field_name in sorted(set(new_fields) - set(old_fields)):
            field = new_fields[field_name]
            if field['required'] and not field['read_only']:
                # Every existing config for this resource is now incomplete.
                record(
                    BREAKING,
                    'required_field_added',
                    f'{model_name}.{field_name}',
                )
            else:
                record(FEATURE, 'field_added', f'{model_name}.{field_name}')

        for field_name in sorted(set(old_fields) - set(new_fields)):
            record(BREAKING, 'field_removed', f'{model_name}.{field_name}')

        for field_name in sorted(set(old_fields) & set(new_fields)):
            path = f'{model_name}.{field_name}'
            old_field, new_field = old_fields[field_name], new_fields[field_name]

            if old_field.get('api_only') != new_field.get('api_only'):
                # A column becoming an API-only field is a move within the API,
                # not a removal from it.
                record(
                    INTERNAL,
                    'field_moved_to_api_only'
                    if new_field.get('api_only')
                    else 'field_moved_from_api_only',
                    path,
                    f"{old_field['type']} -> {new_field['type']}",
                )
            elif old_field['type'] != new_field['type']:
                old_base = old_field['type'].split(':', 1)[0]
                new_base = new_field['type'].split(':', 1)[0]
                if old_base != new_base:
                    record(
                        BREAKING,
                        'field_type_changed',
                        path,
                        f"{old_field['type']} -> {new_field['type']}",
                    )

            if old_field['api_name'] != new_field['api_name']:
                # Renames both the wire field and the Terraform attribute.
                record(
                    BREAKING,
                    'api_name_changed',
                    path,
                    f"{old_field['api_name']} -> {new_field['api_name']}",
                )

            if new_field['read_only'] and not old_field['read_only']:
                record(BREAKING, 'field_became_read_only', path)
            elif old_field['read_only'] and not new_field['read_only']:
                record(FEATURE, 'field_became_writable', path)

            if old_field.get('api_only') or new_field.get('api_only'):
                continue

            if old_field['clear_with'] != new_field['clear_with']:
                # Losing a way to clear a value breaks the generated update path:
                # the provider sends what used to work and NetBox rejects it, or
                # accepts and ignores it, leaving a diff that never converges.
                severity = (
                    BREAKING
                    if new_field['clear_with'] == CLEAR_UNSUPPORTED
                    else FEATURE
                )
                record(
                    severity,
                    'clear_semantics_changed',
                    path,
                    f"{old_field['clear_with']} -> {new_field['clear_with']}",
                )

            if new_field['required'] and not old_field['required']:
                record(BREAKING, 'field_became_required', path)
            elif old_field['required'] and not new_field['required']:
                record(FEATURE, 'field_became_optional', path)

            old_max = old_field.get('max_length')
            new_max = new_field.get('max_length')
            if old_max != new_max and old_max is not None and new_max is not None:
                # A tighter bound rejects values that used to apply cleanly.
                severity = BREAKING if new_max < old_max else FEATURE
                record(severity, 'max_length_changed', path, f'{old_max} -> {new_max}')

            old_values = set(old_field.get('values') or [])
            new_values = set(new_field.get('values') or [])
            if old_values or new_values:
                exhaustive = new_field.get('exhaustive', False)
                gained = sorted(new_values - old_values)
                lost = sorted(old_values - new_values)
                if gained:
                    record(FEATURE, 'enum_values_added', path, ', '.join(gained))
                if lost:
                    # Only a break if the provider validates the set. A
                    # deployment can add its own values to an open enum, so the
                    # generator emits no validator and nothing tightens.
                    record(
                        BREAKING if exhaustive else INTERNAL,
                        'enum_values_removed',
                        path,
                        ', '.join(lost),
                    )

    return changes


def verdict(changes):
    """The smallest provider version bump that honestly covers these changes."""

    if any(change['severity'] == BREAKING for change in changes):
        return 'major'
    if any(change['severity'] == FEATURE for change in changes):
        return 'minor'
    return 'patch'


def build_mask(versions, root=DEFAULT_MODELS_ROOT):
    """
    Fold each version's surface into a union schema with version intervals.

    Every element records the version it appeared in and the last version it was
    present in, so the provider can answer "does this target have this
    attribute" from an embedded table rather than by probing the API.
    """

    surfaces = {version: surface(load_model(version, root)) for version in versions}

    def intervals(present_in):
        """present_in: versions where the element exists, in release order."""
        ordered = [version for version in versions if version in present_in]
        spans = []
        for version in ordered:
            if spans and versions.index(version) == versions.index(spans[-1][1]) + 1:
                spans[-1][1] = version
            else:
                spans.append([version, version])
        entry = {'since': spans[0][0], 'until': spans[-1][1]}
        # Contiguity is the norm; a gap means NetBox removed something and put
        # it back, which the provider must not paper over.
        if len(spans) > 1:
            entry['spans'] = [list(span) for span in spans]
        if entry['until'] == versions[-1]:
            entry['until'] = None
        return entry

    mask = {'mask_version': 1, 'netbox_versions': list(versions), 'models': {}}

    all_models = sorted({name for s in surfaces.values() for name in s})
    for model_name in all_models:
        present = {v for v, s in surfaces.items() if model_name in s}
        model_entry = intervals(present)

        latest = max(present, key=lambda v: parse_version(v))
        model_entry['api_managed'] = surfaces[latest][model_name]['api_managed']
        model_entry['endpoint'] = surfaces[latest][model_name]['endpoint']

        # A model that is writable in any supported version keeps its resource.
        # Taking the newest version's answer alone would drop the resource from
        # a minor release whenever NetBox withdraws a writable endpoint mid-series,
        # as it did for NetBoxScript in 4.6.8.
        managed_in = [
            version
            for version in versions
            if version in present and surfaces[version][model_name]['api_managed']
        ]
        if managed_in and len(managed_in) != len(present):
            model_entry['api_managed_in'] = managed_in

        model_entry['fields'] = {}

        all_fields = sorted(
            {
                name
                for version in present
                for name in surfaces[version][model_name]['fields']
            }
        )
        for field_name in all_fields:
            field_present = {
                version
                for version in present
                if field_name in surfaces[version][model_name]['fields']
            }
            field_entry = intervals(field_present)

            latest_field = surfaces[
                max(field_present, key=lambda v: parse_version(v))
            ][model_name]['fields'][field_name]
            field_entry['type'] = latest_field['type']
            field_entry['read_only'] = latest_field['read_only']
            field_entry['api_name'] = latest_field['api_name']
            field_entry['clear_with'] = latest_field['clear_with']

            # Clear semantics can differ per version, and the update path has to
            # follow the connected target rather than the newest extraction.
            clear_by_version = {
                version: surfaces[version][model_name]['fields'][field_name][
                    'clear_with'
                ]
                for version in field_present
            }
            if len(set(clear_by_version.values())) > 1:
                field_entry['clear_with_by_version'] = {
                    version: clear_by_version[version]
                    for version in versions
                    if version in clear_by_version
                }

            # Required in *some* supported version means the union schema has to
            # mark it Optional and enforce requiredness per target at plan time.
            required_in = [
                version
                for version in versions
                if version in field_present
                and surfaces[version][model_name]['fields'][field_name]['required']
            ]
            if required_in:
                field_entry['required_in'] = required_in

            # Writability varies by version too: ExportTemplate.data_file is
            # read-only up to 4.7.1 and writable from 4.7.2. Without the list,
            # plan-time gating would accept a value that a 4.7.1 target ignores.
            writable_in = [
                version
                for version in versions
                if version in field_present
                and not surfaces[version][model_name]['fields'][field_name]['read_only']
            ]
            if writable_in and len(writable_in) != len(field_present):
                field_entry['writable_in'] = writable_in

            if latest_field.get('values') is not None:
                union = sorted(
                    {
                        value
                        for version in field_present
                        for value in surfaces[version][model_name]['fields'][
                            field_name
                        ].get('values')
                        or []
                    },
                    key=str,
                )
                field_entry['exhaustive'] = latest_field['exhaustive']
                field_entry['values'] = union
                # Only record per-value intervals where they differ from the
                # field's own, which keeps the mask to the values that actually
                # arrived or left mid-series.
                value_spans = {}
                for value in union:
                    value_present = {
                        version
                        for version in field_present
                        if value
                        in (
                            surfaces[version][model_name]['fields'][field_name].get(
                                'values'
                            )
                            or []
                        )
                    }
                    if value_present != field_present:
                        value_spans[value] = intervals(value_present)
                if value_spans:
                    field_entry['value_spans'] = value_spans

            model_entry['fields'][field_name] = field_entry

        mask['models'][model_name] = model_entry

    return mask


def print_changes(changes, stream=sys.stdout):
    by_severity = {severity: [] for severity in SEVERITY_ORDER}
    for change in changes:
        by_severity[change['severity']].append(change)

    for severity in SEVERITY_ORDER:
        entries = by_severity[severity]
        if not entries:
            continue
        print(f'  {severity}: {len(entries)}', file=stream)
        for change in entries:
            detail = f" ({change['detail']})" if 'detail' in change else ''
            print(f"    {change['kind']}: {change['path']}{detail}", file=stream)


def cmd_classify(args):
    before = surface(load_model(args.before, args.root))
    after = surface(load_model(args.after, args.root))
    changes = classify(before, after)

    if args.json:
        json.dump(
            {
                'before': args.before,
                'after': args.after,
                'verdict': verdict(changes),
                'changes': changes,
            },
            sys.stdout,
            indent=2,
        )
        print()
        return 0

    print(f'{args.before} -> {args.after}: provider bump = {verdict(changes)}')
    if not changes:
        print('  no provider-visible change')
    else:
        print_changes(changes)
    return 0


def cmd_chain(args):
    versions = args.versions or discover_versions(args.root)
    surfaces = {version: surface(load_model(version, args.root)) for version in versions}

    print(f'Provider-visible change across {len(versions)} NetBox versions\n')
    tally = {'major': 0, 'minor': 0, 'patch': 0}

    for before, after in zip(versions, versions[1:]):
        changes = classify(surfaces[before], surfaces[after])
        bump = verdict(changes)
        tally[bump] += 1
        breaking = sum(1 for c in changes if c['severity'] == BREAKING)
        summary = f'{before} -> {after}: {bump}'
        if changes:
            summary += f' ({len(changes)} change(s), {breaking} breaking)'
        else:
            summary += ' (no provider-visible change)'
        print(summary)
        if args.verbose and changes:
            print_changes(changes)

    print(
        f"\nmajor: {tally['major']}  minor: {tally['minor']}  patch: {tally['patch']}"
    )
    return 0


def cmd_mask(args):
    versions = args.versions or discover_versions(args.root)
    mask = build_mask(versions, args.root)

    payload = json.dumps(mask, indent=2 if args.pretty else None, sort_keys=True)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + '\n')
        field_count = sum(len(m['fields']) for m in mask['models'].values())
        print(
            f"wrote {out} covering {len(mask['netbox_versions'])} versions, "
            f"{len(mask['models'])} models, {field_count} fields "
            f'({len(payload) / 1024:.0f} KiB)'
        )
    else:
        print(payload)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument(
        '--root',
        type=Path,
        default=DEFAULT_MODELS_ROOT,
        help='directory of data models (default: $NETBOX_DATA_MODELS)',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    p_classify = sub.add_parser('classify', help='classify one version pair')
    p_classify.add_argument('before')
    p_classify.add_argument('after')
    p_classify.add_argument('--json', action='store_true')
    p_classify.set_defaults(func=cmd_classify)

    p_chain = sub.add_parser('chain', help='classify every consecutive pair')
    p_chain.add_argument('versions', nargs='*')
    p_chain.add_argument('-v', '--verbose', action='store_true')
    p_chain.set_defaults(func=cmd_chain)

    p_mask = sub.add_parser('mask', help='build the embedded version mask')
    p_mask.add_argument('versions', nargs='*')
    p_mask.add_argument('--out')
    p_mask.add_argument('--pretty', action='store_true')
    p_mask.set_defaults(func=cmd_mask)

    args = parser.parse_args(argv)
    if args.root is None:
        parser.error('give --root or set NETBOX_DATA_MODELS')
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
