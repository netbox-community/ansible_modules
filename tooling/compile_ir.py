#!/usr/bin/env python3
"""
Compile NetBox's data models into the collection's IR.

The collection contains no per-model logic. tooling/generate.py renders a
module file per model from this IR, and one generic runtime in
plugins/module_utils interprets each module's entry: how to find the object a
task refers to, how to resolve a name to an ID, what to send, how to compare,
how to clear. That makes the IR the collection's contract with NetBox, which
is why it is committed and diffed between releases.

The IR is the union of every NetBox version in the supported range, with
per-version facts wherever they differ, so a module can refuse a field the
connected NetBox does not have instead of sending it to be ignored.

Every field the API exposes is in the IR. A type outside the known vocabulary
stops compilation and is listed, rather than being dropped and leaving a
module narrower than NetBox.

The data models are read from --root, or from the directory in
NETBOX_DATA_MODELS.

Usage:
    python3 tooling/compile_ir.py --series 4.6,4.7 --out ir/ir.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from compat import (  # noqa: E402
    DEFAULT_MODELS_ROOT,
    INTERNAL_FIELD_PREFIX,
    SERVER_OWNED_FIELDS,
    clear_semantics,
    discover_versions,
    load_model,
    parse_version,
)

IR_VERSION = 1

DOCS_BASE = 'https://netboxlabs.com/docs/netbox/models'

ROOT = Path(__file__).resolve().parent.parent
OPERATIONS = ROOT / 'schema' / 'operations.yaml'
OVERRIDES = ROOT / 'schema' / 'overrides.yaml'

# The endpoint operations a module's lifecycle needs: it reads back what it
# creates, compares, updates and deletes.
LIFECYCLE = ('list', 'create', 'read', 'update', 'delete')

# A field whose API name has one of these words as a part must be listed under
# secrets or not_secrets in schema/operations.yaml before the IR compiles.
SECRET_WORDS = frozenset(
    {'credential', 'credentials', 'key', 'passphrase', 'passwd', 'password', 'psk', 'secret', 'token'}
)

# The vocabulary the runtime knows how to map. Anything else stops compilation.
SCALAR_KINDS = {
    'string': ('string', None),
    'text': ('string', None),
    'uuid': ('string', 'uuid'),
    'date': ('string', 'date'),
    'datetime': ('string', 'datetime'),
    'duration': ('string', 'duration'),
    'wwn': ('string', 'wwn'),
    'macaddress': ('string', 'macaddress'),
    'ipaddress': ('string', 'ipaddress'),
    'ipnetwork': ('string', 'ipnetwork'),
    'content_type': ('string', 'content_type'),
    'int': ('int', None),
    'float': ('float', None),
    'bool': ('bool', None),
    'json': ('json', None),
    'list:content_type': ('string_set', 'content_type'),
    'list:string': ('string_list', None),
    'array:string': ('string_list', None),
    'array:ipnetwork': ('string_list', 'ipnetwork'),
    'array:int': ('int_list', None),
    'array:json': ('json_list', None),
    'list:json': ('json_list', None),
    'array:array:string': ('string_list_list', None),
    'array:intrange': ('int_list_list', 'intrange'),
}

# How each runtime kind is declared to Ansible's argument spec. References
# are raw: a name, a slug, an ID or a dict of filters.
ANSIBLE_TYPES = {
    'string': ('str', None),
    'int': ('int', None),
    'float': ('float', None),
    'bool': ('bool', None),
    'json': ('raw', None),
    'enum': ('raw', None),
    'ref': ('raw', None),
    'ref_set': ('list', 'raw'),
    'tag_names': ('list', 'raw'),
    'polymorphic': ('raw', None),
    'string_set': ('list', 'str'),
    'string_list': ('list', 'str'),
    'int_list': ('list', 'int'),
    'json_list': ('list', 'raw'),
    'string_list_list': ('list', 'list'),
    'int_list_list': ('list', 'list'),
    'object_list': ('list', 'dict'),
    'file': ('path', None),
}

NORMALISATION_STEPS = frozenset({'strip', 'lowercase', 'uppercase', 'uppercase_hex_colon', 'empty_to_null'})

UI_ONLY_HELP = {'A comma-separated list of tags.'}

SHARED_DESCRIPTIONS = {
    'created': 'When NetBox created the object.',
    'last_updated': 'When the object was last modified.',
    'description': 'A brief description.',
    'comments': 'Free-form comments, in Markdown.',
    'name': 'Name of the object.',
    'slug': 'URL-friendly unique shorthand.',
    'tags': 'Tags to apply, by name or slug. The tags must already exist.',
    'custom_fields': 'Custom field values, keyed by custom field name. Only the keys given are compared and set.',
    'owner': 'The owner responsible for the object.',
}

SINGULAR_EXCEPTIONS = {'chassis': 'chassis'}

UNIT_WORDS = {
    'W': 'watts', 'kW': 'kilowatts', 'V': 'volts', 'A': 'amperes', 'U': 'rack units', 'mm': 'millimetres',
    's': 'seconds', 'min': 'minutes', 'B': 'bytes', 'KB': 'kilobytes', 'MB': 'megabytes',
}

NORMALISATION_PHRASES = {
    'lowercase': 'lower-cased',
    'uppercase': 'upper-cased',
    'uppercase_hex_colon': 'as upper-case octets separated by colons',
    'empty_to_null': 'with an empty value as null',
}


def humanise(name):
    return name.replace('_', ' ').strip()


def singularise(word):
    if word in SINGULAR_EXCEPTIONS:
        return SINGULAR_EXCEPTIONS[word]
    for plural, singular in (('ies', 'y'), ('sses', 'ss'), ('xes', 'x'), ('ches', 'ch')):
        if word.endswith(plural):
            return word[: -len(plural)] + singular
    if word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def class_snake(model_name):
    """NetBoxIPSecProfile -> ip_sec_profile. A fallback; endpoint names win."""
    base = model_name[len('NetBox'):] if model_name.startswith('NetBox') else model_name
    base = re.sub(r'(?<=[a-z])(?=[A-Z])', '_', base)
    base = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])', '_', base)
    return base.lower()


def endpoint_name(endpoint):
    """'ipam.ip_addresses' -> 'ip_address'. None for sub-path endpoints."""
    if not endpoint or '/' in endpoint:
        return None
    _, _, resource = endpoint.partition('.')
    words = resource.split('_')
    words[-1] = singularise(words[-1])
    return '_'.join(words)


def endpoint_path(endpoint):
    """'dcim.device_types' -> 'dcim/device-types', as NetBox routes it."""
    app, _, resource = endpoint.partition('.')
    return f'{app}/{resource.replace("_", "-")}'


def assign_type_names(models):
    """
    Module names come from NetBox's own endpoint names, which carry its
    spelling (ipsec_profile, l2vpn). Two apps can share an endpoint name, dcim
    and virtualization both have `interfaces`, so on a collision the model
    whose class name agrees keeps it and the others fall back to the class
    name (vm_interface).
    """
    candidates = {name: endpoint_name(model.get('endpoint')) or class_snake(name) for name, model in models.items()}
    by_candidate = {}
    for name, candidate in candidates.items():
        by_candidate.setdefault(candidate, []).append(name)
    assigned = {}
    for candidate, names in by_candidate.items():
        if len(names) == 1:
            assigned[names[0]] = candidate
            continue
        keeper = [n for n in names if class_snake(n) == candidate]
        for n in names:
            assigned[n] = candidate if n in keeper[:1] else class_snake(n)
    if len(set(assigned.values())) != len(assigned):
        clashes = sorted(v for v in set(assigned.values()) if list(assigned.values()).count(v) > 1)
        raise SystemExit(f'module names still collide after fallback: {clashes}')
    return assigned


def pluralise(word):
    if word.endswith(('s', 'x', 'ch', 'sh')):
        return word + 'es'
    if word.endswith('y') and word[-2:-1] not in 'aeiou':
        return word[:-1] + 'ies'
    return word + 's'


def assign_list_names(models, type_names):
    """
    The lookup plugin's terms are NetBox's plural endpoint names
    (ip_addresses, written ip-addresses as the previous collection did).
    Where two endpoints share one, the model that keeps the singular name
    keeps the plural and the others pluralise their type name.
    """
    candidates = {}
    for name, model in models.items():
        endpoint = model.get('endpoint')
        if endpoint and '/' not in endpoint:
            candidates[name] = endpoint.partition('.')[2]
    by_candidate = {}
    for name, candidate in candidates.items():
        by_candidate.setdefault(candidate, []).append(name)
    singular = set(type_names.values())
    assigned = {}
    for candidate, names in by_candidate.items():
        for n in names:
            keeps = len(names) == 1 or endpoint_name(models[n]['endpoint']) == type_names[n]
            plural = candidate if keeps else pluralise(type_names[n])
            assigned[n] = plural + '_list' if plural in singular else plural
    taken = list(assigned.values()) + list(singular)
    clashes = sorted({v for v in assigned.values() if taken.count(v) > 1})
    if clashes:
        raise SystemExit(f'lookup terms collide: {clashes}')
    return assigned


def field_kind(field_type, enums, unknown):
    if field_type.startswith('enum:'):
        enum = enums.get(field_type[len('enum:'):]) or {}
        values = enum.get('values') or {}
        labels = enum.get('labels') or {}
        return 'enum', None, {
            'base': 'int' if enum.get('base_type') == 'int' else 'string',
            'values': list(values.values()),
            'labels': {str(values[k]): labels[k] for k in values if k in labels},
            'exhaustive': bool(enum.get('exhaustive', False)),
        }
    if field_type == 'list:ref:NetBoxTag':
        return 'tag_names', 'NetBoxTag', None
    if field_type.startswith('list:ref:'):
        return 'ref_set', field_type[len('list:ref:'):], None
    if field_type.startswith('ref:'):
        targets = field_type[len('ref:'):]
        if '|' in targets:
            return 'polymorphic', targets.split('|'), None
        return 'ref', targets, None
    if field_type == 'list:object':
        return 'object_list', None, None
    if field_type == 'file':
        return 'file', None, None
    if field_type.startswith('api_only:'):
        return 'json', None, None
    if field_type in SCALAR_KINDS:
        return SCALAR_KINDS[field_type][0], None, None
    unknown.add(field_type)
    return None, None, None


def field_format(field_type):
    if field_type in SCALAR_KINDS:
        return SCALAR_KINDS[field_type][1]
    return None


def object_items(items, enums, unknown):
    out = {}
    for name, item_type in (items or {}).items():
        kind, target, enum = field_kind(item_type, enums, unknown)
        if kind not in ('string', 'int', 'float', 'bool', 'enum', 'ref'):
            unknown.add(f'list:object member {item_type}')
        out[name] = {'kind': kind, 'target': target, 'enum': enum, 'format': field_format(item_type)}
    return out


def regex_pattern(v):
    pattern = v.get('pattern')
    if (v.get('regex_flags') or 0) & 2:
        pattern = '(?i)' + pattern
    return pattern


def validators_of(field):
    out = {}
    for v in field.get('validators') or []:
        kind = v.get('type')
        if kind in ('min_value', 'max_value', 'min_length'):
            out[kind] = v.get('value')
        elif kind == 'regex':
            out.setdefault('patterns', []).append(regex_pattern(v))
        elif kind == 'forbidden_regex':
            out.setdefault('forbidden_patterns', []).append(regex_pattern(v))
        elif kind == 'format' and v.get('format') == 'slug':
            out.setdefault('patterns', []).append(r'^[-a-zA-Z0-9_]+$')
        elif kind == 'exclusion':
            out['exclude'] = v.get('values')
        else:
            out.setdefault('server_only', []).append(v.get('name') or v.get('format') or kind)
    if field.get('max_length') is not None:
        out['max_length'] = field['max_length']
    return out


def supplied_entry(entry):
    out = {
        'mechanism': entry.get('mechanism'),
        'from': entry.get('from'),
        'written_by': entry.get('written_by') or [],
        'overwrites': bool(entry.get('overwrites_sent_value', False)),
    }
    if entry.get('when_sent'):
        out['when_sent'] = list(entry['when_sent'])
    return out


def unique_alone(model):
    return {
        c['fields'][0] for c in model.get('unique_constraints') or []
        if isinstance(c, dict) and len(c.get('fields') or []) == 1 and not c.get('condition')
    }


def version_field(field_name, field, enums, unknown):
    if field.get('db_only') or field_name.startswith(INTERNAL_FIELD_PREFIX):
        return None
    field_type = field.get('api_type') or field.get('type', '')
    kind, target, enum = field_kind(field_type, enums, unknown)
    api = field.get('api_name') or field_name

    polymorphic = None
    mapping = (field.get('api_mapping') or {}).get('polymorphic') or {}
    if kind == 'polymorphic':
        polymorphic = {'type_field': mapping.get('type_field'), 'id_field': mapping.get('id_field')}
    pair = {'type_field': mapping['type_field'], 'id_field': mapping['id_field']} \
        if mapping.get('type_field') and mapping.get('id_field') else None

    normalisation = list(field.get('normalisation') or [])
    for step in normalisation:
        if step not in NORMALISATION_STEPS:
            unknown.add(f'normalisation step {step}')
    supplied = [supplied_entry(e) for e in field.get('supplied_by_netbox') or []]

    return {
        'api': api,
        'type': field_type,
        'kind': kind,
        'format': field_format(field_type),
        'target': target,
        'enum': enum,
        'required': bool(field.get('required', True)),
        # A polymorphic reference is read-only as the API renders it, but is
        # written through its type and id halves, so to a task it is writable.
        'read_only': (bool(field.get('read_only', False)) or field_name in SERVER_OWNED_FIELDS)
        and not (kind == 'polymorphic' and polymorphic and polymorphic.get('type_field')),
        'write_only': bool(field.get('write_only', False)),
        'clear': clear_semantics(field),
        'has_default': 'default' in field,
        'default': field.get('default'),
        'default_from_config': bool(field.get('default_from_config', False)),
        'cleared_without': field.get('cleared_without') or [],
        'normalisation': normalisation,
        'supplied': supplied,
        'server_filled': bool(supplied),
        'read_only_on_update': bool(field.get('read_only_on_update', False)),
        'refused_on_update': field.get('on_update') == 'refused',
        'unit': field.get('unit'),
        'unit_field': field.get('unit_field'),
        'slug_source': field.get('slug_source'),
        'polymorphic': polymorphic,
        'pair': pair,
        'items': None,
        'validators': validators_of(field),
        'help': str(field.get('description') or '').strip(),
        'api_only': None,
        'sensitive': bool(field.get('sensitive', False)),
        'sensitive_keys': field.get('sensitive_keys') or None,
    }


def implied_polymorphic_fields(model, exposed):
    """
    Polymorphic references the baseline only states through their halves: a
    content-type field whose mapping names an object field (contact
    assignment's C(object), tunnel termination's C(termination)) that is not
    itself in the baseline. The object field is the one a task writes, so it
    is made here, open to any content type.
    """
    made = {}
    fields = model.get('fields') or {}
    apis = {vf['api'] for vf in exposed.values()}
    for field_name, field in fields.items():
        mapping = (field.get('api_mapping') or {}).get('polymorphic') or {}
        object_field = mapping.get('object_field')
        if field.get('type') != 'content_type' or not object_field or object_field in apis:
            continue
        if field_name not in exposed or mapping.get('id_field') not in fields:
            continue
        if field.get('db_only') or fields[mapping['id_field']].get('db_only'):
            continue
        made[object_field] = {
            'api': object_field,
            'type': 'ref:*',
            'kind': 'polymorphic',
            'format': None,
            'target': [],
            'enum': None,
            'required': bool(field.get('required', not field.get('nullable', False))),
            'read_only': False,
            'write_only': False,
            'clear': clear_semantics(field),
            'has_default': False,
            'default': None,
            'default_from_config': False,
            'cleared_without': [],
            'normalisation': [],
            'supplied': [],
            'server_filled': False,
            'read_only_on_update': bool(field.get('read_only_on_update', False)),
            'refused_on_update': field.get('on_update') == 'refused',
            'unit': None,
            'unit_field': None,
            'slug_source': None,
            'polymorphic': {'type_field': mapping['type_field'], 'id_field': mapping['id_field']},
            'pair': None,
            'items': None,
            'validators': {},
            'help': humanise(object_field),
            'api_only': None,
            'sensitive': False,
            'sensitive_keys': None,
        }
    return made


def api_only_field(field_name, spec, enums, unknown):
    on_write = spec.get('on_write')
    if 'type' in spec:
        field_type = spec['type']
        kind, target, enum = field_kind(field_type, enums, unknown)
    else:
        field_type = f"api_only:{spec.get('kind', 'unresolved')}"
        kind, target, enum = 'json', None, None
    required = bool(spec.get('required', False))
    return {
        'api': field_name,
        'type': field_type,
        'kind': kind,
        'format': field_format(field_type),
        'target': target,
        'enum': enum,
        'required': required,
        'read_only': on_write == 'not_saved',
        'write_only': on_write == 'instruction',
        'clear': 'unsupported',
        'has_default': False,
        'default': None,
        'default_from_config': False,
        'cleared_without': [],
        'normalisation': [],
        'supplied': [],
        'server_filled': on_write in (None, 'saved') and not required,
        'read_only_on_update': False,
        'refused_on_update': spec.get('on_update') == 'refused',
        'unit': None,
        'unit_field': None,
        'slug_source': None,
        'polymorphic': None,
        'pair': None,
        'items': object_items(spec.get('items'), enums, unknown) if kind == 'object_list' else None,
        'validators': {},
        'help': '',
        'api_only': {'kind': spec.get('kind', 'unresolved'), 'writes': spec.get('writes'), 'on_write': on_write},
        'sensitive': bool(spec.get('sensitive', False)),
        'sensitive_keys': None,
    }


def response_only_field(field_name, spec, enums, unknown):
    field_type = spec.get('type', '')
    kind, target, enum = field_kind(field_type, enums, unknown)
    return {
        'api': field_name,
        'type': field_type,
        'kind': kind,
        'format': field_format(field_type),
        'target': target,
        'enum': enum,
        'required': False,
        'read_only': True,
        'write_only': False,
        'clear': 'unsupported',
        'has_default': False,
        'default': None,
        'default_from_config': False,
        'cleared_without': [],
        'normalisation': [],
        'supplied': [],
        'server_filled': False,
        'read_only_on_update': False,
        'refused_on_update': False,
        'unit': None,
        'unit_field': None,
        'slug_source': None,
        'polymorphic': None,
        'pair': None,
        'items': None,
        'validators': {},
        'help': '',
        'api_only': None,
        'sensitive': bool(spec.get('sensitive', False)),
        'sensitive_keys': None,
        'response_only': True,
    }


def per_version(values_by_version, versions):
    present = [v for v in versions if v in values_by_version]
    distinct = {json.dumps(values_by_version[v], sort_keys=True) for v in present}
    if len(distinct) == 1:
        return values_by_version[present[0]], None
    return values_by_version[present[-1]], {v: values_by_version[v] for v in present}


def supplied_notes(field, type_names):
    def named(name):
        return f'C({name})'

    def source_of(path):
        root, _, rest = path.partition('.')
        return f"the {humanise(root)}'s C({rest})" if rest else named(root)

    out = []
    for entry in field['supplied']:
        source = entry['from']
        if entry.get('when_sent'):
            sent = ' and '.join(named(n) for n in entry['when_sent'])
            out.append(f'NetBox fills this from {sent} when they are sent and it is not.')
            continue
        if entry['mechanism'] == 'derived':
            writers = ', '.join(
                f'C(netbox_{type_names[m]})' if m in type_names else m for m in entry['written_by']
            ) or 'related objects'
            out.append(f'NetBox recalculates this when {writers} objects change.')
        elif entry['mechanism'] == 'authentication':
            out.append('NetBox sets this when someone authenticates, replacing a configured value.')
        elif entry['mechanism'] == 'data_sync':
            file = named(source) if source else 'its data file'
            out.append(f'NetBox replaces this with the content of the data file {file} names whenever the object syncs.')
        elif source and entry['overwrites']:
            root = source.split('.')[0]
            out.append(f'NetBox copies this from {source_of(source)} whenever {named(root)} is set, replacing a given value.')
        elif source:
            out.append(f'NetBox copies this from {source_of(source)} when it is left unset.')
        elif entry['overwrites']:
            out.append('NetBox sets this itself, replacing a given value.')
        elif field['api'] == 'custom_fields':
            out.append('NetBox fills in the defaults of configured custom fields.')
        else:
            out.append('NetBox sets this when it is left unset.')
    return out


def describe_field(field, type_names, immutable=False, newest=None):
    """Terse, correct option documentation built from facts the IR carries."""
    fixed = field['read_only_on_update'] or immutable
    help_text = field['help']
    api = field['api']
    trivial = (
        not help_text
        or help_text.lower() == humanise(api).lower()
        or help_text in UI_ONLY_HELP
    )
    kind = field['kind']

    if api in SHARED_DESCRIPTIONS:
        text = SHARED_DESCRIPTIONS[api]
    elif kind == 'polymorphic':
        halves = field['polymorphic'] or {}
        targets = ', '.join(f'C(netbox_{type_names[t]})' for t in field['target'] if t in type_names)
        which = f'one of {targets}' if targets else 'any NetBox object'
        text = (
            f'The object this is assigned to: {which}. Give a dict of filters that identifies it, '
            f"with C(type) naming its content type (such as V(dcim.interface)) when the filters alone do not; "
            f"or set C({halves.get('type_field')}) and C({halves.get('id_field')}) directly."
        )
    elif not trivial:
        text = help_text[0].upper() + help_text[1:]
        if not text.endswith('.'):
            text += '.'
        if kind == 'ref' and field['target'] in type_names:
            text += f" A C(netbox_{type_names[field['target']]}), by name, slug or ID, or a dict of filters."
        elif kind == 'ref_set' and field['target'] in type_names:
            text += f" A list of C(netbox_{type_names[field['target']]}) objects, each by name, slug or ID, or a dict of filters."
    elif kind == 'ref' and field['target'] in type_names:
        text = f"The C(netbox_{type_names[field['target']]}), by name, slug or ID, or a dict of filters that identifies it."
    elif kind == 'ref_set' and field['target'] in type_names:
        text = f"C(netbox_{type_names[field['target']]}) objects, each by name, slug or ID, or a dict of filters."
    elif kind == 'json' and field['api_only']:
        text = f'{humanise(api).capitalize()}, in the shape the NetBox API accepts.'
    elif kind == 'object_list':
        writes = (field['api_only'] or {}).get('writes')
        made = f", each saved as a C(netbox_{type_names[writes]})" if writes in type_names else ''
        text = f'{humanise(api).capitalize()}, as a list of dicts{made}.'
    elif field['format'] == 'content_type':
        text = f'{humanise(api).capitalize()}, as C(app.model), such as V(dcim.device).'
    else:
        text = humanise(api).capitalize() + '.'

    notes = []
    enum = field['enum']
    if enum and enum['exhaustive'] and len(enum['values']) <= 12:
        notes.append('One of ' + ', '.join(f'V({v})' for v in enum['values']) + '; the label, such as the NetBox UI shows, is accepted too.')
    elif enum and enum['exhaustive']:
        notes.append('One of the values NetBox defines; the label, such as the NetBox UI shows, is accepted too.')
    elif enum:
        notes.append(
            'One of ' + ', '.join(f'V({v})' for v in enum['values'][:12])
            + (', ...' if len(enum['values']) > 12 else '')
            + ', or any value the deployment adds through C(FIELD_CHOICES). A label is accepted too.'
        )
    if field['has_default'] and field['default'] not in (None, {}, [], '') and not field['read_only']:
        notes.append(f"Defaults to V({json.dumps(field['default'])}) for a new object.")
    if field['default_from_config']:
        notes.append("Defaults to the value set in NetBox's configuration.")
    for sentence in supplied_notes(field, type_names):
        if sentence not in notes:
            notes.append(sentence)
    if field['server_filled'] and not field['supplied']:
        notes.append('NetBox fills this in from related objects.')
    if field['cleared_without']:
        others = ', '.join(f'C({c})' for c in field['cleared_without'])
        notes.append(f'NetBox clears this when {others} is unset.')
    phrases = [NORMALISATION_PHRASES[s] for s in field['normalisation'] if s in NORMALISATION_PHRASES]
    if phrases:
        notes.append(f"NetBox stores this {', '.join(phrases)}.")
    if field.get('unit') == '%':
        notes.append('A percentage.')
    elif field.get('unit'):
        notes.append(f"In {UNIT_WORDS.get(field['unit'], field['unit'])}.")
    elif field.get('unit_field'):
        notes.append(f"In the unit C({field['unit_field']}) sets.")
    if field.get('slug_source'):
        notes.append(f"Left unset, it is derived from C({field['slug_source']}) when the object is created.")
    on_write = (field['api_only'] or {}).get('on_write')
    if on_write == 'instruction':
        notes.append('Sent when the object is created, and never read back.')
    elif field['write_only']:
        notes.append('Write-only: NetBox never returns it, so it is sent on every run and cannot be compared.')
    if fixed and not field['read_only']:
        notes.append('NetBox does not allow this to change once the object exists.')
    if field['clear'] == 'null':
        notes.append('Set to V(null) to clear it.')
    elif field['clear'] == 'empty_string':
        notes.append('Set to an empty string to clear it.')
    if field['since'] != field['first_supported']:
        notes.append(f"Requires NetBox {field['since']} or later.")
    if field['until']:
        notes.append(f"Not available after NetBox {field['until']}.")
    if field.get('required_in'):
        required = field['required_in']
        span = f'{required[0]} to {required[-1]}' if len(required) > 1 else required[0]
        notes.append(f'Required on NetBox {span}.')
    if field.get('writable_in'):
        writable, last = field['writable_in'], field['until'] or newest
        if last is None or writable[-1] == last:
            notes.append(f'Writable from NetBox {writable[0]}.')
        elif writable[0] == field['since']:
            notes.append(f'Writable up to NetBox {writable[-1]}.')
        else:
            notes.append(f"Writable on NetBox {', '.join(writable)}.")
    return [text] + notes


def compile_ir(versions, root=DEFAULT_MODELS_ROOT):
    versions = sorted(versions, key=parse_version)
    schemas = {v: load_model(v, root) for v in versions}
    unknown = set()

    model_views = {}
    anomalies = set()
    for version, schema in schemas.items():
        enums = schema.get('enums') or {}
        for model_name, model in (schema.get('models') or {}).items():
            view = model_views.setdefault(model_name, {'versions': {}, 'fields': {}})
            view['versions'][version] = model
            exposed = {}
            for field_name, field in (model.get('fields') or {}).items():
                vf = version_field(field_name, field, enums, unknown)
                if vf is not None:
                    exposed[field_name] = vf
            for field_name, synthetic in implied_polymorphic_fields(model, exposed).items():
                exposed[field_name] = synthetic
            for field_name, spec in (model.get('api_only_fields') or {}).items():
                if field_name not in (model.get('fields') or {}):
                    exposed[field_name] = api_only_field(field_name, spec, enums, unknown)
            for field_name, spec in (model.get('response_only_fields') or {}).items():
                if field_name not in exposed:
                    exposed[field_name] = response_only_field(field_name, spec, enums, unknown)

            by_wire = {}
            for field_name, vf in exposed.items():
                by_wire.setdefault(vf['api'], []).append(field_name)
            for wire, claimants in by_wire.items():
                if len(claimants) < 2:
                    continue
                renamed = [n for n in claimants if n != wire]
                if len(renamed) != 1:
                    raise SystemExit(f'{model_name} {version}: {claimants} all claim wire name {wire!r}')
                for shadowed in (n for n in claimants if n == wire):
                    del exposed[shadowed]
                    anomalies.add(
                        f'{model_name}.{shadowed} is shadowed on the wire by {renamed[0]} '
                        f"(api_name {wire!r}) and should be marked db_only"
                    )
            for field_name, vf in exposed.items():
                view['fields'].setdefault(field_name, {})[version] = vf

    if unknown:
        lines = []
        for model_name, view in sorted(model_views.items()):
            for field_name, by_version in sorted(view['fields'].items()):
                for vf in by_version.values():
                    if vf['type'] in unknown:
                        lines.append(f'  {model_name}.{field_name}: {vf["type"]}')
                        break
        raise SystemExit('unknown field types; teach the runtime these before compiling:\n' + '\n'.join(sorted(set(lines))))

    overlay = yaml.safe_load(OVERRIDES.read_text()) or {} if OVERRIDES.exists() else {}
    for path, override in (overlay.get('fields') or {}).items():
        model_name, _, field_name = path.partition('.')
        by_version = (model_views.get(model_name) or {}).get('fields', {}).get(field_name)
        if not by_version:
            raise SystemExit(f'schema/overrides.yaml: {path} is not a field the API exposes')
        for vf in by_version.values():
            if 'normalisation' in override:
                vf['normalisation'] = list(override['normalisation'])
            if 'supplied_by_netbox' in override:
                vf['supplied'] = [supplied_entry(e) for e in override['supplied_by_netbox']]
                vf['server_filled'] = bool(vf['supplied'])
        anomalies.add(f'{path}: {" ".join(str(override.get("evidence", "")).split())} (override; until the data model records it)')

    latest_models = {name: view['versions'][max(view['versions'], key=parse_version)] for name, view in model_views.items()}
    type_names = assign_type_names(latest_models)
    list_names = assign_list_names(latest_models, type_names)

    ir_models = {}
    for model_name in sorted(model_views):
        view = model_views[model_name]
        present = [v for v in versions if v in view['versions']]
        latest = view['versions'][present[-1]]
        endpoint = latest.get('endpoint')
        operations = {v: view['versions'][v].get('endpoint_operations') for v in present}

        def answers(v, *ops):
            return operations[v] is None or set(ops) <= set(operations[v])

        managed = {
            v: bool(view['versions'][v].get('api_managed', True))
            and bool(view['versions'][v].get('endpoint'))
            and '/' not in view['versions'][v].get('endpoint', '')
            and answers(v, *LIFECYCLE)
            for v in present
        }
        managed_any = any(managed.values())
        managed_in = [v for v in present if managed[v]] if managed_any and not all(managed.values()) else None
        content_type = latest.get('content_type') or ''
        app, _, short = content_type.partition('.')

        fixed_at_create = set(latest.get('immutable_references') or []) | {
            name for name, by_version in view['fields'].items()
            if any(vf.get('refused_on_update') for v, vf in by_version.items() if v in present)
        }

        fields = {}
        for field_name in sorted(view['fields']):
            by_version = view['fields'][field_name]
            field_present = [v for v in present if v in by_version]
            newest = dict(by_version[field_present[-1]])
            newest['since'] = field_present[0]
            newest['until'] = None if field_present[-1] == versions[-1] else field_present[-1]
            newest['first_supported'] = versions[0]

            required = {v: by_version[v]['required'] for v in field_present}
            newest['required'], required_in = per_version(required, field_present)
            if required_in:
                newest['required_in'] = [v for v in field_present if required[v]]
                newest['required'] = False

            writable = {v: not by_version[v]['read_only'] for v in field_present}
            if any(writable.values()) and not all(writable.values()):
                newest['writable_in'] = [v for v in field_present if writable[v]]
                newest['read_only'] = False

            clear = {v: by_version[v]['clear'] for v in field_present}
            newest['clear'], clear_by_version = per_version(clear, field_present)
            if clear_by_version:
                newest['clear_by_version'] = clear_by_version

            if newest['enum']:
                union, labels = [], {}
                for v in field_present:
                    for value in by_version[v]['enum']['values']:
                        if value not in union:
                            union.append(value)
                    labels.update(by_version[v]['enum']['labels'])
                spans = {}
                for value in union:
                    has = [v for v in field_present if value in by_version[v]['enum']['values']]
                    if has != field_present:
                        spans[str(value)] = has
                newest['enum'] = dict(newest['enum'], values=union, labels=labels)
                if spans:
                    newest['enum']['values_in'] = spans

            keys = {}
            for v in field_present:
                for backend, names in (by_version[v].get('sensitive_keys') or {}).items():
                    keys.setdefault(backend, set()).update(names)
            sensitive = any(by_version[v].get('sensitive') for v in field_present)
            newest.pop('sensitive', None)
            newest.pop('sensitive_keys', None)
            if not newest.get('response_only'):
                newest.pop('response_only', None)
            if sensitive or keys:
                newest['secret'] = True
            if keys:
                newest['sensitive_keys'] = {b: sorted(n) for b, n in sorted(keys.items())}

            newest['description'] = describe_field(
                newest, type_names, immutable=field_name in fixed_at_create, newest=versions[-1]
            )
            del newest['help']
            newest.pop('refused_on_update', None)
            del newest['first_supported']
            fields[field_name] = newest

        # A field the data model records under another name in a later
        # version, with the same wire name, is one option.
        by_api = {}
        for field_name, field in fields.items():
            by_api.setdefault(field['api'], []).append(field_name)
        for api, names in by_api.items():
            if len(names) != 2:
                continue
            older, newer = sorted(names, key=lambda n: parse_version(fields[n]['since']))
            a, b = fields[older], fields[newer]
            if a['until'] and parse_version(a['until']) < parse_version(b['since']) and a['kind'] == b['kind']:
                b['since'] = a['since']
                del fields[older]

        for field in list(fields.values()):
            pair = field.pop('pair', None)
            halves = [fields.get(pair['type_field']), fields.get(pair['id_field'])] if pair else []
            if halves and all(h is not None and not h['read_only'] for h in halves):
                for half, other in ((halves[0], halves[1]), (halves[1], halves[0])):
                    half['set_with'] = other['api']
                    half['description'].append(f"Set together with C({other['api']}).")

        refused = {}
        for v in present:
            for rule in view['versions'][v].get('validation_rules') or []:
                condition = rule.get('condition') or {}
                if rule.get('type') == 'refuses_when' and list(condition) == ['unset'] and len(condition['unset']) == 1:
                    refused.setdefault(condition['unset'][0], []).append(v)
        for field_name, refused_in in refused.items():
            field = fields.get(field_name)
            if not field or field['read_only']:
                continue
            field['refused_unset_in'] = refused_in
            sent = [n for s in field['supplied'] for n in s.get('when_sent') or []]
            unless = f", unless {' and '.join(f'C({n})' for n in sent)} are given to fill it" if sent else ''
            field['description'].append(f'NetBox refuses to create one without it{unless}.')

        description = str(latest.get('description') or humanise(class_snake(model_name))).strip()
        description = description[0].upper() + description[1:]
        if not description.endswith('.'):
            description += '.'

        creates = latest.get('on_create_creates') or []
        creates_note = None
        if creates:
            via = sorted({c.get('via') for c in creates if c.get('via')})
            made = ', '.join(sorted(
                f"C(netbox_{type_names[c['model']]})"
                if (latest_models.get(c['model']) or {}).get('endpoint')
                else humanise(class_snake(c['model'])) + 's'
                for c in creates if c.get('model') in type_names
            ))
            creates_note = (
                f"Creating one also creates its components from the templates on its "
                f"{' or '.join(f'C({v})' for v in via)}: {made}."
            )

        filters = None
        for v in present:
            stated = view['versions'][v].get('filters')
            if stated is None:
                continue
            filters = filters or {}
            for name, spec in stated.items():
                entry = filters.setdefault(name, {'lookups': [], 'versions': []})
                entry['lookups'] = sorted(set(entry['lookups']) | set((spec or {}).get('lookups') or []))
                entry['versions'].append(v)
        for entry in (filters or {}).values():
            if entry['versions'] == present:
                entry['versions'] = None
        extensible = sorted({view['versions'][v].get('filters_extensible_by') for v in present} - {None})

        if managed_any and not any(not f['read_only'] for f in fields.values()):
            managed_any, managed_in = False, None

        # The natural key, where the model has one; the union across
        # versions, each field kept only where the field exists.
        natural_key = []
        for v in present:
            for name in view['versions'][v].get('natural_key_fields') or []:
                if name not in natural_key and name in fields:
                    natural_key.append(name)

        ir_models[model_name] = {
            'type_name': type_names[model_name],
            'module': f'netbox_{type_names[model_name]}',
            'description': description,
            'creates_note': creates_note,
            'filters': filters,
            'filters_extensible_by': extensible[0] if extensible else None,
            'content_type': content_type or None,
            'app': app or None,
            'endpoint': endpoint_path(endpoint) if endpoint else None,
            'resource': managed_any,
            'managed_in': managed_in,
            'readable': bool(endpoint) and '/' not in endpoint and any(answers(v, 'read') for v in present),
            'list_name': list_names.get(model_name) if any(answers(v, 'list') for v in present) else None,
            'since': present[0],
            'until': None if present[-1] == versions[-1] else present[-1],
            'natural_key': natural_key,
            'identity': {'fields': natural_key, 'source': 'natural_key', 'filters': {}} if natural_key else None,
            'unique_fields': sorted(set.intersection(*(unique_alone(view['versions'][v]) for v in present))),
            'immutable': sorted(fixed_at_create),
            'update_requires': [],
            'fixture_needs': None,
            'legacy': {},
            'legacy_options': {},
            'legacy_empty_name': None,
            'result_alias': None,
            'docs_url': f'{DOCS_BASE}/{app}/{short}/' if app and short else None,
            'fields': fields,
        }

    operations = apply_operations(ir_models, type_names, set(list_names.values()))

    first = schemas[versions[0]]
    return {
        'ir_version': IR_VERSION,
        'netbox_versions': versions,
        'source': {'schema_version': first.get('schema_version')},
        'data_model_anomalies': sorted(anomalies),
        'models': ir_models,
        'module_aliases': operations['aliases'],
        'module_tombstones': operations['tombstones'],
        'lookup_term_aliases': operations['lookup_aliases'],
        'not_secrets': operations['not_secrets'],
    }


def apply_operations(ir_models, type_names, list_names):
    ops = yaml.safe_load(OPERATIONS.read_text()) or {}

    def field_of(model_name, field_name, where):
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml {where}: {model_name} is not a managed model')
        field = model['fields'].get(field_name)
        if not field:
            raise SystemExit(f'schema/operations.yaml {where}: {model_name} has no field {field_name}')
        return model, field

    # Identity for the models NetBox declares no natural key for.
    for model_name, spec in (ops.get('identity') or {}).items():
        where = f'identity.{model_name}'
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml {where}: {model_name} is not a managed model')
        if model['identity']:
            raise SystemExit(f'schema/operations.yaml {where}: the data model declares a natural key already; remove it')
        names = spec if isinstance(spec, list) else spec['fields']
        filters = {} if isinstance(spec, list) else dict(spec.get('filters') or {})
        for name in names:
            field_of(model_name, name, where)
        for query, path in filters.items():
            root = re.split(r'[\[.]', path, 1)[0]
            if root not in names:
                raise SystemExit(f'schema/operations.yaml {where}: filter {query} reads {root}, which is not an identity field')
            if model['filters'] is not None and query not in model['filters']:
                raise SystemExit(f'schema/operations.yaml {where}: {query} is not a filter of {model_name}')
        model['identity'] = {'fields': list(names), 'source': 'declared', 'filters': filters}

    for model_name, names in (ops.get('identity_also') or {}).items():
        where = f'identity_also.{model_name}'
        model = ir_models.get(model_name)
        if not model or not model['resource'] or not model['identity']:
            raise SystemExit(f'schema/operations.yaml {where}: not a managed model with an identity')
        for name in names:
            field_of(model_name, name, where)
            if name in model['identity']['fields']:
                raise SystemExit(f'schema/operations.yaml {where}: {name} is in the identity already')
            model['identity']['fields'].append(name)
        model['identity']['source'] = model['identity']['source'] + '+declared'

    for model_name, names in (ops.get('unordered') or {}).items():
        where = f'unordered.{model_name}'
        for name in names:
            field = field_of(model_name, name, where)[1]
            if field['kind'] not in ('string_list', 'int_list', 'json_list'):
                raise SystemExit(f'schema/operations.yaml {where}: {name} is not a list field')
            field['unordered'] = True

    for model_name, names in (ops.get('identity_namespaces') or {}).items():
        where = f'identity_namespaces.{model_name}'
        model = ir_models.get(model_name)
        if not model or not model['resource'] or not model['identity']:
            raise SystemExit(f'schema/operations.yaml {where}: not a managed model with an identity')
        for name in names:
            field = field_of(model_name, name, where)[1]
            if name not in model['identity']['fields']:
                raise SystemExit(f'schema/operations.yaml {where}: {name} is not in the identity {model["identity"]["fields"]}')
            if field['kind'] != 'ref' or field['required']:
                raise SystemExit(f'schema/operations.yaml {where}: {name} is not an optional reference')
        model['identity']['namespaces'] = list(names)
    for model in ir_models.values():
        if model['identity'] is not None:
            model['identity'].setdefault('namespaces', [])

    missing = sorted(n for n, m in ir_models.items() if m['resource'] and not m['identity'])
    if missing:
        raise SystemExit(
            'these models have no natural key in the data model; declare their identity in schema/operations.yaml:\n'
            + '\n'.join(f'  {n}' for n in missing)
        )

    wire = ops.get('allocation') or {}
    for model_name, spec in (ops.get('allocators') or {}).items():
        where = f'allocators.{model_name}'
        model, allocated = field_of(model_name, spec['allocates'], where)
        inherits = [field_of(model_name, name, where)[1] for name in spec.get('inherits') or []]
        sources = []
        for source in spec['sources']:
            target = ir_models.get(source['target'])
            if not target or not target['endpoint'] or not source['path'].startswith(target['endpoint'] + '/{id}/'):
                raise SystemExit(f"schema/operations.yaml {where}: {source['path']} is not under {source['target']}'s endpoint")
            within = source.get('within_filter')
            if within and model['filters'] is not None and within not in model['filters']:
                raise SystemExit(f'schema/operations.yaml {where}: {within} is not a filter of {model_name}')
            sources.append({
                'attribute': source['attribute'],
                'target': source['target'],
                'path': source['path'],
                'within_filter': within,
                'description': f"The C(netbox_{target['type_name']}) to allocate from, by name or ID, or a dict of filters.",
            })
        options = [
            {
                'attribute': o['attribute'],
                'kind': o['kind'],
                'required': bool(o.get('required', False)),
                'description': o['description'],
            }
            for o in spec.get('options') or []
        ]
        names = [s['attribute'] for s in sources] + [o['attribute'] for o in options]
        if len(set(names)) != len(names):
            raise SystemExit(f'schema/operations.yaml {where}: allocate_from attributes collide: {names}')
        one_of = ' or '.join(f'C({s["attribute"]})' for s in sources)
        model['allocate_from'] = {
            'allocates': allocated['api'],
            'inherits': [f['api'] for f in inherits],
            'sources': sources,
            'options': options,
            'exhausted_status': wire.get('exhausted_status'),
            'retry_on_status': wire.get('retry_on_status') or [],
            'description': (
                f"Have NetBox choose C({allocated['api']}): the first free one in the given {one_of}. "
                f"Give this or C({allocated['api']}). With I(state=present), an existing object in the source "
                f"that matches the other fields given is used instead of allocating another; "
                f"I(state=new) always allocates."
            ),
        }
        allocated['description'].append('Give this or C(allocate_from).')
        for f in inherits:
            f['description'].append('When allocating, NetBox sets it from the source.')

    apply_legacy(ir_models, ops.get('legacy') or {}, ops.get('legacy_options') or {})
    for model_name, key in (ops.get('result_aliases') or {}).items():
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml result_aliases.{model_name}: not a managed model')
        if key == model['type_name']:
            raise SystemExit(f'schema/operations.yaml result_aliases.{model_name}: {key} is the type name already')
        model['result_alias'] = str(key)
    for model_name, rule in (ops.get('legacy_empty_name') or {}).items():
        model = field_of(model_name, 'name', f'legacy_empty_name.{model_name}')[0]
        if rule != 'uuid':
            raise SystemExit(f'schema/operations.yaml legacy_empty_name.{model_name}: only uuid is known')
        model['legacy_empty_name'] = rule

    for model_name, spec in (ops.get('fixture_needs') or {}).items():
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml fixture_needs.{model_name}: not a managed model')
        if not spec.get('version') or not spec.get('reason'):
            raise SystemExit(f'schema/operations.yaml fixture_needs.{model_name}: give version and reason')
        model['fixture_needs'] = {'version': str(spec['version']), 'reason': str(spec['reason'])}

    for model_name, names in (ops.get('update_requires') or {}).items():
        for field_name in names:
            model = field_of(model_name, field_name, f'update_requires.{model_name}')[0]
        model['update_requires'] = list(names)

    aliases = {}
    for alias, model_name in (ops.get('module_aliases') or {}).items():
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml module_aliases.{alias}: {model_name} is not a managed model')
        if alias == model['module'] or alias in {m['module'] for m in ir_models.values()}:
            raise SystemExit(f'schema/operations.yaml module_aliases.{alias}: that is already a module name')
        aliases[alias] = model['module']
    tombstones = dict(ops.get('module_tombstones') or {})
    for name in tombstones:
        if name in {m['module'] for m in ir_models.values()} or name in aliases:
            raise SystemExit(f'schema/operations.yaml module_tombstones.{name}: that is a module or alias name')

    endpoints = {m['endpoint'] for m in ir_models.values() if m.get('endpoint')}
    lookup_aliases = {}
    for term, endpoint in (ops.get('lookup_term_aliases') or {}).items():
        if endpoint not in endpoints:
            raise SystemExit(f'schema/operations.yaml lookup_term_aliases.{term}: {endpoint} is not an endpoint')
        lookup_aliases[term] = endpoint

    not_secrets = apply_secrets(ir_models, ops.get('secrets') or {}, ops.get('not_secrets') or {})
    return {'aliases': aliases, 'tombstones': tombstones, 'not_secrets': not_secrets, 'lookup_aliases': lookup_aliases}


LEGACY_KINDS = ('alias', 'wrap', 'polymorphic', 'terminations', 'member', 'range', 'values', 'allocate', 'dropped', 'consumed')


def apply_legacy(ir_models, legacy, legacy_options):
    """
    The 3.x names and shapes under `data` that each model accepts, checked
    against the model: the field an entry maps to must exist, and an old
    name must not be a field name itself.
    """
    for model_name, entries in legacy.items():
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml legacy.{model_name}: not a managed model')
        by_api = {f['api']: f for f in model['fields'].values()}
        compiled = {}
        for old, spec in entries.items():
            where = f'legacy.{model_name}.{old}'
            if old in by_api and not (by_api[old]['read_only'] and isinstance(spec, dict) and 'dropped' in spec):
                raise SystemExit(f'schema/operations.yaml {where}: {old} is a field of the API; nothing to alias')
            if isinstance(spec, str):
                entry = {'kind': 'alias', 'field': spec}
            elif 'dropped' in spec:
                entry = {'kind': 'dropped', 'reason': str(spec['dropped'])}
            elif 'values' in spec:
                entry = {'kind': 'values', 'values': {str(k): dict(v) for k, v in spec['values'].items()}}
                for mapping in entry['values'].values():
                    for api in mapping:
                        if api not in by_api:
                            raise SystemExit(f'schema/operations.yaml {where}: {model_name} has no field {api}')
            elif 'allocate' in spec:
                allocation = model.get('allocate_from') or {}
                attributes = {s['attribute'] for s in allocation.get('sources') or []} | {o['attribute'] for o in allocation.get('options') or []}
                if spec['allocate'] not in attributes:
                    raise SystemExit(f'schema/operations.yaml {where}: {model_name} allocate_from has no {spec["allocate"]}')
                entry = {'kind': 'allocate', 'attribute': spec['allocate'], 'when_option': spec.get('when_option')}
            elif 'terminations' in spec:
                entry = {'kind': 'terminations', 'field': spec['terminations'], 'type_from': spec['type_from']}
            elif 'member' in spec:
                entry = {'kind': 'member', 'field': spec['member'], 'key': spec['key']}
            elif 'range' in spec:
                entry = {'kind': 'range', 'field': spec['range'], 'end': spec['end'], 'default': spec['default']}
            elif 'field' in spec and 'wrap' in spec:
                entry = {'kind': 'wrap', 'field': spec['field']}
            elif 'field' in spec and ('type' in spec or 'type_from' in spec):
                entry = {'kind': 'polymorphic', 'field': spec['field'], 'type': spec.get('type'), 'type_from': spec.get('type_from')}
            else:
                raise SystemExit(f'schema/operations.yaml {where}: not a legacy entry the compiler knows')
            if 'field' in entry and entry['field'] not in by_api:
                raise SystemExit(f'schema/operations.yaml {where}: {model_name} has no field {entry["field"]}')
            if entry['kind'] == 'member' and by_api[entry['field']]['kind'] != 'object_list':
                raise SystemExit(f'schema/operations.yaml {where}: {entry["field"]} is not a list of objects')
            if entry['kind'] == 'polymorphic' and by_api[entry['field']]['kind'] != 'polymorphic':
                raise SystemExit(f'schema/operations.yaml {where}: {entry["field"]} is not a generic reference')
            compiled[old] = entry
        # A key another entry reads its content type from is taken in too.
        for entry in list(compiled.values()):
            source = entry.get('type_from')
            if source and source not in compiled and source not in by_api:
                compiled[source] = {'kind': 'consumed'}
        model['legacy'] = compiled
    for model_name, options in legacy_options.items():
        model = ir_models.get(model_name)
        if not model or not model['resource']:
            raise SystemExit(f'schema/operations.yaml legacy_options.{model_name}: not a managed model')
        compiled_options = {}
        for name, spec in options.items():
            if 'kind' not in spec or 'ignored' not in spec:
                raise SystemExit(f'schema/operations.yaml legacy_options.{model_name}.{name}: give kind and ignored')
            entry = {'kind': spec['kind'], 'ignored': str(spec['ignored'])}
            for old, new in (spec.get('identity_filter') or {}).items():
                if model['filters'] is not None and (old not in model['filters'] or new not in model['filters']):
                    raise SystemExit(f'schema/operations.yaml legacy_options.{model_name}.{name}: {old} and {new} must be filters')
                entry['identity_filter'] = {old: new}
            if spec.get('keep_parent'):
                if spec['keep_parent'] not in {f['api'] for f in model['fields'].values()}:
                    raise SystemExit(f'schema/operations.yaml legacy_options.{model_name}.{name}: {spec["keep_parent"]} is not a field')
                entry['keep_parent'] = spec['keep_parent']
            compiled_options[name] = entry
        model['legacy_options'] = compiled_options


def apply_secrets(ir_models, secrets, not_secrets):
    def lookup(path, where):
        model_name, _, field_name = path.partition('.')
        field = ((ir_models.get(model_name) or {}).get('fields') or {}).get(field_name)
        if not field:
            raise SystemExit(f'schema/operations.yaml {where}: {path} is not a field the API exposes')
        return field

    for path in secrets:
        field = lookup(path, f'secrets.{path}')
        if field.get('secret'):
            raise SystemExit(f'schema/operations.yaml secrets.{path}: the data model marks it sensitive already; remove it')
        field['secret'] = True
    for path in not_secrets:
        field = lookup(path, f'not_secrets.{path}')
        if field.get('secret'):
            raise SystemExit(f'schema/operations.yaml not_secrets.{path}: the data model marks it sensitive')

    for model in ir_models.values():
        for field in model['fields'].values():
            if not field.get('secret'):
                continue
            if field['read_only']:
                field['description'].append('Sensitive; not logged.')
            elif field.get('sensitive_keys'):
                held = ', '.join(
                    f'the C({key}) for C({backend})' for backend, keys in field['sensitive_keys'].items() for key in keys
                )
                field['description'].append(f'Can hold secrets ({held}), so it is not logged.')
            else:
                field['description'].append('A secret; not logged.')

    unclassified = sorted(
        f'{model_name}.{field_name}'
        for model_name, model in ir_models.items()
        for field_name, field in model['fields'].items()
        if SECRET_WORDS & set(field['api'].split('_'))
        and not field.get('secret')
        and f'{model_name}.{field_name}' not in not_secrets
    )
    if unclassified:
        raise SystemExit(
            'these fields look like they may hold secrets, and the data model does not mark them sensitive; '
            'list each under secrets or not_secrets in schema/operations.yaml:\n'
            + '\n'.join(f'  {p}' for p in unclassified)
        )
    return sorted(not_secrets)


def summarise(ir):
    models = ir['models'].values()
    fields = [f for m in models for f in m['fields'].values()]
    kinds = {}
    for f in fields:
        kinds[f['kind']] = kinds.get(f['kind'], 0) + 1
    print(
        f"IR for NetBox {ir['netbox_versions'][0]}–{ir['netbox_versions'][-1]}: "
        f"{sum(1 for m in models if m['resource'])} modules, "
        f"{sum(1 for m in models if m['list_name'])} lookup terms, "
        f"{sum(1 for m in models if not m['endpoint'])} models without an API endpoint, "
        f"{len(fields)} fields"
    )
    print('  kinds: ' + ', '.join(f'{k} {n}' for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])))
    declared = sorted(m['type_name'] for m in models if m['resource'] and m['identity']['source'] == 'declared')
    print(f'  identity declared in schema/operations.yaml: {len(declared)}')
    for anomaly in ir['data_model_anomalies']:
        print(f'  data model anomaly: {anomaly}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('versions', nargs='*')
    parser.add_argument('--series', help='every version in these minor series, comma-separated, e.g. 4.6,4.7')
    parser.add_argument('--root', type=Path, default=DEFAULT_MODELS_ROOT)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    if args.root is None:
        parser.error('give --root or set NETBOX_DATA_MODELS')
    versions = list(args.versions)
    if args.series:
        series = [s.strip() for s in args.series.split(',') if s.strip()]
        versions += [v for v in discover_versions(args.root) if any(v.startswith(s + '.') for s in series)]
    if not versions:
        parser.error('give versions or --series')
    ir = compile_ir(sorted(set(versions), key=parse_version), args.root)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ir, indent=1, sort_keys=True) + '\n')
    summarise(ir)
    print(f'wrote {out} ({out.stat().st_size / 1024:.0f} KiB)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
