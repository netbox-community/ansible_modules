#!/usr/bin/env python3
"""
What each NetBox release changed in the API as a playbook sees it, read from
the IR's per-version data (`since`, `until`, `required_in`, `writable_in`,
`clear_by_version`, `values_in`), so the notes for a release are written by
the data model rather than by hand.

Used by generate.py for docs/netbox-versions.md, and run on its own to
compare two IRs when a release is onboarded:

    release_notes.py OLD_IR NEW_IR [--fragment changelogs/fragments/NAME.yml]

prints the releases the new IR adds and what they change, and writes a
changelog fragment for them.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import yaml


def version_key(version):
    return tuple(int(part) for part in str(version).split('.'))


def _previous(versions, version):
    index = versions.index(version)
    return versions[index - 1] if index else None


def _spans(versions, listed):
    """The versions in `listed` as it reads to a person: 'from 4.7.0', 'up to 4.6.10'."""
    listed = [v for v in versions if v in set(listed)]
    if not listed:
        return 'never'
    if listed[0] == versions[0] and listed[-1] == versions[-1]:
        return 'always'
    if listed[-1] == versions[-1]:
        return f'from {listed[0]}'
    if listed[0] == versions[0]:
        return f'up to {listed[-1]}'
    return f'from {listed[0]} to {listed[-1]}'


def changes_for(ir, version):
    """
    The API changes `version` made, as lists of (module, text) pairs:
    models and fields added or removed, choices added or removed, and fields
    whose required, writable or clearing semantics changed from the release
    before. Only models the collection manages are described.
    """
    versions = ir['netbox_versions']
    before = _previous(versions, version)
    out = {'models_added': [], 'models_removed': [], 'fields_added': [], 'fields_removed': [], 'choices': [], 'semantics': []}
    for name, model in sorted(ir['models'].items(), key=lambda kv: kv[1]['module'] or kv[0]):
        if not model['resource']:
            continue
        module = model['module']
        if model['since'] == version and version != versions[0]:
            out['models_added'].append((module, f"{module} - new: {model['content_type']}."))
            continue  # its fields are new with it
        if before and model['until'] == before:
            out['models_removed'].append((module, f"{module} - removed: NetBox {version} has no {model['content_type']}."))
            continue
        for field in sorted(model['fields'].values(), key=lambda f: f['api']):
            api = field['api']
            if field['since'] == version and version != versions[0]:
                out['fields_added'].append((module, f"{module} - C({api}) added."))
                continue
            if before and field['until'] == before:
                out['fields_removed'].append((module, f"{module} - C({api}) removed."))
                continue
            enum = field.get('enum') or {}
            for value, listed in sorted((enum.get('values_in') or {}).items()):
                if version in listed and (before is None or before not in listed) and version != versions[0]:
                    out['choices'].append((module, f"{module} - C({api}) takes V({value})."))
                elif before in (listed or []) and version not in listed:
                    out['choices'].append((module, f"{module} - C({api}) no longer takes V({value})."))
            if before:
                for key, label in (('required_in', 'required'), ('writable_in', 'writable')):
                    listed = field.get(key)
                    if listed is not None:
                        was, now = before in listed, version in listed
                        if was != now:
                            out['semantics'].append((module, f"{module} - C({api}) is {'' if now else 'no longer '}{label}."))
                by_version = field.get('clear_by_version') or {}
                if version in by_version and before in by_version and by_version[version] != by_version[before]:
                    was, now = by_version[before], by_version[version]
                    if was == 'unsupported':
                        text = f"{module} - C({api}) can be cleared, with {describe_clear(now)}."
                    elif now == 'unsupported':
                        text = f"{module} - C({api}) can no longer be cleared."
                    else:
                        text = f"{module} - C({api}) is cleared with {describe_clear(now)} (was {describe_clear(was)})."
                    out['semantics'].append((module, text))
    return out


def describe_clear(how):
    return {'null': 'V(null)', 'empty_string': 'an empty string'}.get(how, how)


def markdown(ir):
    """docs/netbox-versions.md: newest release first; releases that changed nothing are listed as such."""
    versions = ir['netbox_versions']
    lines = [
        '# What each NetBox release changed in the API',
        '',
        'Generated by `tooling/generate.py` from the NetBox data models; do not edit. For every NetBox release the',
        'collection covers, the object types, fields and choices the release added or removed, and the fields',
        'whose rules changed, named as a playbook names them (module and `data` key). A module refuses a field',
        'or choice the connected NetBox does not have and says which release it needs, so this is also the',
        "list of what a playbook written for a newer NetBox cannot do on an older one.",
        '',
        f'Releases covered: {versions[0]} to {versions[-1]} ({len(versions)}).',
        '',
    ]
    for version in reversed(versions):
        changes = changes_for(ir, version)
        lines.append(f'## NetBox {version}')
        lines.append('')
        if version == versions[0]:
            lines.append(f'The oldest release covered; everything not listed under a later release is available here.')
            lines.append('')
            continue
        if not any(changes.values()):
            lines.append('No change to the API of the object types the collection manages.')
            lines.append('')
            continue
        for key, title in (
            ('models_added', 'New object types'), ('models_removed', 'Object types removed'),
            ('fields_added', 'Fields added'), ('fields_removed', 'Fields removed'),
            ('choices', 'Choices'), ('semantics', 'Rules changed'),
        ):
            if changes[key]:
                lines.append(f'### {title}')
                lines.append('')
                for _module, text in changes[key]:
                    lines.append(f'- {_plain(text)}')
                lines.append('')
    return '\n'.join(lines)


def _plain(text):
    """Ansible's C()/V() markup as Markdown code."""
    return re.sub(r'[CV]\(([^)]*)\)', r'`\1`', text)


def fragment(ir, versions_added, models_gone=(), fields_gone=()):
    """
    A changelog fragment for the collection release that onboards the given
    NetBox releases: one line saying which, plus the per-module changes, in
    antsibull-changelog's sections.
    """
    out = {'minor_changes': [], 'breaking_changes': []}
    covered = ', '.join(versions_added)
    out['minor_changes'].append(f"All modules and plugins - NetBox {covered} {'is' if len(versions_added) == 1 else 'are'} covered.")
    for version in versions_added:
        changes = changes_for(ir, version)
        for key in ('models_added', 'fields_added', 'choices', 'semantics'):
            for _module, text in changes[key]:
                out['minor_changes'].append(text.replace(' - ', f' - NetBox {version}: ', 1))
        for key in ('models_removed', 'fields_removed'):
            for _module, text in changes[key]:
                out['breaking_changes'].append(text.replace(' - ', f' - NetBox {version}: ', 1))
    for name in models_gone:
        out['breaking_changes'].append(f'{name} - removed: no NetBox release the collection covers has it.')
    for module, api in fields_gone:
        out['breaking_changes'].append(f'{module} - C({api}) removed: no NetBox release the collection covers has it.')
    return {k: v for k, v in out.items() if v}


def compare(old, new):
    """The releases, models and fields the new IR has that the old one lacks, and the reverse."""
    versions_added = [v for v in new['netbox_versions'] if v not in old['netbox_versions']]
    versions_dropped = [v for v in old['netbox_versions'] if v not in new['netbox_versions']]
    old_modules = {m['module'] for m in old['models'].values() if m['resource']}
    new_modules = {m['module'] for m in new['models'].values() if m['resource']}
    models_gone = sorted(old_modules - new_modules)
    fields_gone = []
    for name, model in old['models'].items():
        if not model['resource'] or name not in new['models']:
            continue
        new_apis = {f['api'] for f in new['models'][name]['fields'].values()}
        for field in model['fields'].values():
            if field['api'] not in new_apis:
                fields_gone.append((model['module'], field['api']))
    return versions_added, versions_dropped, models_gone, sorted(fields_gone)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('old', type=Path)
    parser.add_argument('new', type=Path)
    parser.add_argument('--fragment', type=Path, help='write a changelog fragment here')
    parser.add_argument('--fragment-dir', type=Path, help='write a changelog fragment named after the releases added, here')
    args = parser.parse_args(argv)
    old = json.loads(args.old.read_text())
    new = json.loads(args.new.read_text())
    versions_added, versions_dropped, models_gone, fields_gone = compare(old, new)
    print(f"NetBox releases added: {', '.join(versions_added) or 'none'}")
    if versions_dropped:
        print(f"NetBox releases dropped: {', '.join(versions_dropped)} (a major release)")
    for version in versions_added:
        changes = changes_for(new, version)
        count = sum(len(v) for v in changes.values())
        print(f"  {version}: {count} change(s) to the API" if count else f"  {version}: no API change")
        for key in ('models_added', 'models_removed', 'fields_added', 'fields_removed', 'choices', 'semantics'):
            for _module, text in changes[key]:
                print(f"    {_plain(text)}")
    if models_gone or fields_gone:
        print('Removed from the collection (every covered release lacks them):')
        for name in models_gone:
            print(f'  module {name}')
        for module, api in fields_gone:
            print(f'  {module}.{api}')
    target = args.fragment
    if args.fragment_dir and versions_added:
        target = args.fragment_dir / f"netbox-{'-'.join(versions_added)}.yml"
    if target:
        if not versions_added and not models_gone and not fields_gone:
            print('nothing to put in a fragment')
            return 0
        body = fragment(new, versions_added, models_gone, fields_gone)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(body, sort_keys=False, width=120, allow_unicode=True))
        print(f'wrote {target}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
