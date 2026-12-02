#!/usr/bin/env python3
"""
Record a fixture factory building every model, and render each recording as
the tasks of an Ansible playbook.

The factory knows the least object NetBox accepts for a model, including
everything it depends on: a device needs a site, a device type and a role.
This runs it against a live NetBox, records every write, deletes everything
again, and turns each recording into module tasks in which dependencies are
earlier tasks and references are the names those tasks gave their objects.
The same recording drives the module's integration test and its EXAMPLES, so
examples are exercised on every test run.

It also records the factory's fullest write of each model, and keeps the
scalar fields that adds as the fixture's `update`, for the test that changes
an existing object.

The factory is NetBox Labs tooling, found on the path in NETBOX_FIXTURE_FACTORY;
the data models are read from NETBOX_DATA_MODELS.

Usage (with testing/netbox.sh up already run):
    python3 tooling/fixtures.py                     # every module
    python3 tooling/fixtures.py NetBoxSite NetBoxDevice
"""

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MODELS_ROOT = Path(os.environ.get('NETBOX_DATA_MODELS', ''))
if os.environ.get('NETBOX_FIXTURE_FACTORY'):
    sys.path.insert(0, os.environ['NETBOX_FIXTURE_FACTORY'])

sys.path.insert(0, str(ROOT / 'tooling'))
from generate import lookup_fields  # noqa: E402

try:
    from conformance import endpoint_to_path
    from conformance_writes import Factory, Unbuildable
except ImportError as missing:
    raise SystemExit(f'set NETBOX_FIXTURE_FACTORY to the directory holding the fixture factory ({missing})')

IR_PATH = ROOT / 'build' / 'ir.json'
OUT = ROOT / 'tests' / 'integration' / 'fixtures'
JOURNAL = ROOT / 'build' / 'fixtures-journal'

SCALAR = ('string', 'int', 'float', 'bool', 'enum')


class PlainDumper(yaml.SafeDumper):
    """No anchors and aliases: a repeated value is written out again."""

    def ignore_aliases(self, data):
        return True

    def increase_indent(self, flow=False, indentless=False):
        # Lists indented under their key, as ansible-lint's yamllint wants.
        return super().increase_indent(flow, False)


class Recording(Factory):
    """A Factory that remembers every successful write, payload included."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.log = []

    def post(self, path, payload):
        status, body = super().post(path, payload)
        if status in (200, 201) and isinstance(body, dict) and 'id' in body:
            self.log.append({'path': path, 'payload': dict(payload), 'id': body['id'], 'response': body})
        return status, body


def load_env():
    env = {}
    for line in (ROOT / 'testing' / '.env').read_text().splitlines():
        if '=' in line:
            key, _, value = line.partition('=')
            env[key.strip()] = value.strip()
    return env


def version_key(v):
    return tuple(int(p) for p in v.split('.'))


class Renderer:
    def __init__(self, ir, schema, version):
        self.ir = ir['models']
        self.version = version_key(version)
        self.off_version = []
        self.by_path = {
            endpoint_to_path(m['endpoint']): name
            for name, m in schema['models'].items()
            if m.get('endpoint')
        }
        self.by_content_type = {
            m['content_type']: name for name, m in schema['models'].items() if m.get('content_type')
        }

    def render(self, steps):
        """The recording as fixture steps: module, data, and the identity each object is referred to by."""
        refs = {}       # (model, id) -> value a task refers to the object by
        out = []
        unresolved, unknown = [], []
        for i, step in enumerate(steps):
            model_name = self.by_path[step['path']]
            model = self.ir[model_name]
            by_api = {f['api']: f for f in model['fields'].values()}
            poly_by_id = {
                f['polymorphic']['id_field']: f for f in model['fields'].values() if f.get('polymorphic')
            }
            poly_type_fields = {f['polymorphic']['type_field']: id_api for id_api, f in poly_by_id.items()}
            label = f"{model['module']} step {i + 1}"

            def resolve(target, value, as_dict=False):
                if isinstance(value, dict):
                    value = value.get('id')
                ref = refs.get((target, value))
                if ref is None:
                    unresolved.append(f'{label}: {target} id {value}')
                    return value
                return ref['dict'] if as_dict else ref['value']

            payload = step['payload']
            data = {}
            for api, value in payload.items():
                field = by_api.get(api)
                if field is None:
                    unknown.append(f'{label}: {api}')
                    continue
                if version_key(field['since']) > self.version or (
                        field['until'] and version_key(field['until']) < self.version):
                    self.off_version.append(f'{label}: {api}')
                    continue
                kind = field['kind']
                if api in poly_by_id:
                    poly = poly_by_id[api]
                    type_api = poly['polymorphic']['type_field']
                    content_type = payload.get(type_api)
                    target = self.by_content_type.get(content_type)
                    if target and isinstance(value, int):
                        ident = resolve(target, value, as_dict=True)
                        data[poly['api']] = dict({'type': content_type}, **ident) if isinstance(ident, dict) \
                            else {'type': content_type, 'id': ident}
                        continue
                if api in poly_type_fields and isinstance(payload.get(poly_type_fields[api]), int):
                    continue  # rendered with its id half
                if kind == 'ref' and isinstance(value, (int, dict)):
                    data[api] = resolve(field['target'], value)
                elif kind in ('ref_set', 'tag_names') and isinstance(value, list):
                    data[api] = [resolve(field['target'], v) for v in value]
                elif kind == 'object_list' and isinstance(value, list):
                    items = field.get('items') or {}
                    type_key = next((k for k in items if items[k].get('format') == 'content_type'), None)
                    id_key = next((k for k in items if k.endswith('_id')), None)
                    members = []
                    for member in value:
                        member = dict(member)
                        if type_key and id_key and isinstance(member.get(id_key), int):
                            target = self.by_content_type.get(member.get(type_key))
                            ident = resolve(target, member[id_key], as_dict=True) if target else None
                            if isinstance(ident, dict):
                                member.pop(id_key)
                                member.update(ident)
                        members.append(member)
                    data[api] = members
                elif api.endswith('_id') and isinstance(value, int) and api[:-3] + '_type' in payload:
                    # a content type and an ID side by side, not recorded as a generic foreign key
                    target = self.by_content_type.get(payload[api[:-3] + '_type'])
                    ident = resolve(target, value, as_dict=True) if target else value
                    data[api] = ident if isinstance(ident, (dict, int)) else {'name': ident}
                else:
                    data[api] = value

            identity_fields = [n for n in model['identity']['fields']]
            identity = {}
            for name in identity_fields:
                api = model['fields'][name]['api']
                # The halves of a polymorphic reference identify the object
                # through the reference itself, never through a recorded ID.
                poly_api = poly_by_id[api]['api'] if api in poly_by_id else \
                    poly_by_id[poly_type_fields[api]]['api'] if api in poly_type_fields else None
                if poly_api and poly_api in data:
                    identity[poly_api] = data[poly_api]
                elif api in data:
                    identity[api] = data[api]
                elif api == 'slug' and 'name' in data:
                    identity[api] = slugify(data['name'])
                elif api in step['response'] and isinstance(step['response'][api], (str, int)):
                    identity[api] = step['response'][api]
            if not identity:
                identity = dict(data)
            # A plain string names an object when a task would look it up by
            # that field (name, slug); anything else is a dict of filters.
            single = len(identity) == 1 and isinstance(next(iter(identity.values())), str) \
                and next(iter(identity)) in lookup_fields(model)
            refs[(model_name, step['id'])] = {
                'dict': identity,
                'value': next(iter(identity.values())) if single else identity,
            }
            out.append({
                'name': f"Ensure the {model['type_name'].replace('_', ' ')} {'exists' if i == len(steps) - 1 else 'it needs exists'}",
                'module': model['module'],
                'data': data,
                'identity': identity,
            })
        return out, unresolved, unknown


def slugify(value):
    import re
    import unicodedata
    value = unicodedata.normalize('NFKD', str(value)).encode('ascii', 'ignore').decode('ascii')
    value = re.sub(r'[^\w\s-]', '', value).strip().lower()
    return re.sub(r'[-\s]+', '-', value)


def record(factory, model_name, include=()):
    factory.log = []
    try:
        path, payload = factory.payload_for(model_name, include=include, left_out={})
        status, body = factory.post(path, payload)
        if status not in (200, 201):
            return None, f'POST returned {status}: {json.dumps(body)[:300] if body else ""}'
        return list(factory.log), None
    except Unbuildable as exc:
        return None, str(exc)
    finally:
        factory.teardown()


def update_from(ir_model, minimal, fullest_steps, renderer):
    """
    Scalar fields the fullest write sets that the least one did not, as an
    update to the least object: the same identity, more fields.
    """
    if not fullest_steps:
        return None
    subject = fullest_steps[-1]
    by_api = {f['api']: f for f in ir_model['fields'].values()}
    poly_halves = set()
    for f in ir_model['fields'].values():
        if f.get('polymorphic'):
            poly_halves.update((f['polymorphic']['id_field'], f['polymorphic']['type_field']))
    immutable = {by_api_name['api'] for n, by_api_name in ir_model['fields'].items() if n in (ir_model.get('immutable') or [])}
    update = dict(minimal['identity'])
    for api, value in subject['payload'].items():
        field = by_api.get(api)
        if not field or field['kind'] not in SCALAR or api in minimal['data'] or api in update:
            continue
        if api in immutable or field.get('server_filled'):
            continue
        if api in poly_halves:
            continue
        if field.get('has_default') and field.get('default') == value:
            continue  # what NetBox set anyway; not a change
        if field.get('write_only') or field.get('read_only_on_update') or field.get('slug_source'):
            continue
        if version_key(field['since']) > renderer.version:
            continue
        update[api] = value
    return update if len(update) > len(minimal['identity']) else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('models', nargs='*')
    args = parser.parse_args(argv)

    env = load_env()
    version = env['NETBOX_VERSION']
    schema = yaml.safe_load((MODELS_ROOT / version / f'{version}.yaml').read_text())
    ir = json.loads(IR_PATH.read_text())
    renderer = Renderer(ir, schema, version)

    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    factory = Recording(env['NETBOX_URL'], env['NETBOX_TOKEN'], schema, journal=JOURNAL)

    names = args.models or sorted(n for n, m in ir['models'].items() if m['resource'])
    out = OUT / '.'.join(version.split('.')[:2])
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / 'fixtures.json'
    report = json.loads(report_path.read_text()) if report_path.exists() and args.models else {}

    for name in names:
        model = ir['models'][name]
        module = model['module']
        target = out / f'{module}.yml'
        # The least write plus the model's identity fields, so the object the
        # test makes is one a task can name (a device with a name).
        identity_fields = [
            n for n in model['identity']['fields']
            if not model['fields'][n]['read_only'] and not model['fields'][n]['required']
            and model['fields'][n]['kind'] in SCALAR
        ]
        steps, reason = record(factory, name, include=identity_fields)
        entry = {'model': name, 'netbox_version': version}
        if steps is None:
            entry.update(status='no_fixture', reason=reason)
            target.unlink(missing_ok=True)
        else:
            renderer.off_version = []
            rendered, unresolved, unknown = renderer.render(steps)
            try:
                include, left_out = factory.fullest_fields(name)
            except Unbuildable:
                include, left_out = [], {}
            update = None
            if include:
                full_steps, _ = record(factory, name, include)
                update = update_from(model, rendered[-1], full_steps, renderer)
            fixture = {
                'model': name,
                'module': module,
                'netbox_version': version,
                'steps': rendered,
            }
            if update:
                fixture['update'] = update
            target.write_text(
                '# Recorded by tooling/fixtures.py from the fixture factory; do not edit.\n'
                + yaml.dump(fixture, Dumper=PlainDumper, sort_keys=False, width=100, allow_unicode=True)
            )
            entry.update(status='fixture', objects=len(rendered), update=bool(update))
            if unresolved:
                entry['unresolved_references'] = unresolved
            if unknown:
                entry['fields_unknown_to_the_ir'] = unknown
            if renderer.off_version:
                entry['fields_not_on_this_version'] = renderer.off_version
            if left_out:
                entry['fullest_left_out'] = dict(left_out)
        report[module] = entry
        mark = 'ok ' if entry['status'] == 'fixture' else '-- '
        print(f"{mark}{module}: {entry.get('objects', '')} {entry.get('reason', '')}".rstrip())

    report_path.write_text(json.dumps(dict(sorted(report.items())), indent=1) + '\n')
    built = sum(1 for e in report.values() if e['status'] == 'fixture')
    print(f'\n{built} of {len(report)} modules have a fixture; report in {report_path.relative_to(ROOT)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
