# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
Value handling shared by the modules, the lookup plugin and the inventory
plugin: NetBox's write normalisation, the wire form of a response value, and
comparison of a desired value with a current one. Nothing here talks to
NetBox.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import datetime
import ipaddress
import json
import re
import unicodedata

from ansible.module_utils.common.text.converters import to_text


class Unset(object):
    """A value a task did not give, as opposed to one it set to null."""

    def __repr__(self):
        return "UNSET"


UNSET = Unset()


def slugify(value):
    """Django's slugify, which NetBox's web form applies to a slug source."""
    value = to_text(value)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^\w\s-]", "", value).strip().lower()
    return re.sub(r"[-\s]+", "-", value)


def hex_colon_upper(value):
    """The one form NetBox stores a MAC address or WWN in."""
    digits = re.sub(r"[^0-9a-fA-F]", "", to_text(value)).upper()
    return ":".join(digits[i:i + 2] for i in range(0, len(digits), 2))


def normalise(value, steps):
    """Apply the data model's write normalisation steps to a value."""
    if value is None or not isinstance(value, str):
        return value
    for step in steps or ():
        if step == "strip":
            value = value.strip()
        elif step == "lowercase":
            value = value.lower()
        elif step == "uppercase":
            value = value.upper()
        elif step == "uppercase_hex_colon":
            value = hex_colon_upper(value)
        elif step == "empty_to_null":
            if value == "":
                return None
    return value


def fit_case(value, validators):
    """
    A string whose only fault against the field's pattern is its case, in
    the case the pattern wants: a colour given as 003EFF where NetBox takes
    ^[0-9a-f]{6}$ (3.x lowercased colours for the same reason).
    """
    patterns = (validators or {}).get("patterns") or []
    if not patterns or not isinstance(value, str):
        return value
    if any(re.match(p, value) for p in patterns):
        return value
    for candidate in (value.lower(), value.upper()):
        if any(re.match(p, candidate) for p in patterns):
            return candidate
    return value


def canonical(value, fmt):
    """A comparable form of a scalar, by the IR's format."""
    if value is None or value == "":
        return value
    try:
        if fmt == "ipaddress":
            return str(ipaddress.ip_interface(to_text(value)))
        if fmt == "ipnetwork":
            return str(ipaddress.ip_network(to_text(value), strict=False))
        if fmt == "macaddress" or fmt == "wwn":
            return hex_colon_upper(value)
        if fmt == "datetime":
            text = to_text(value).replace("Z", "+00:00")
            parsed = datetime.datetime.fromisoformat(text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=datetime.timezone.utc)
            return parsed.isoformat()
        if fmt == "date":
            return str(datetime.date.fromisoformat(to_text(value)))
        if fmt == "uuid":
            return to_text(value).lower()
    except (ValueError, TypeError):
        return value
    return value


def response_id(value):
    """The ID of a related object as a response carries it, or the value itself."""
    if isinstance(value, dict):
        return value.get("id", value)
    return value


def response_enum(value):
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def current_wire(field, value):
    """
    The wire form of a response value for comparison with a desired value:
    related objects become IDs, choices become their value, sets are sorted.
    """
    kind = field["kind"]
    if value is None:
        return None
    if kind == "ref":
        return response_id(value)
    if kind in ("ref_set", "tag_names"):
        return sorted((response_id(v) for v in value), key=_sort_key)
    if kind == "enum":
        return response_enum(value)
    if kind == "polymorphic":
        return None
    if kind in ("string", "int", "float") and isinstance(value, dict) and "value" in value:
        # A choice the data model does not list (a data source's backend
        # type comes from a registry), which NetBox still renders as a choice.
        value = value["value"]
    if kind == "string_set":
        return sorted(value, key=_sort_key)
    if kind == "object_list":
        return sorted((_object_member(v) for v in value), key=_sort_key)
    if kind == "json":
        return value
    if kind == "float":
        return float(value) if value not in ("", None) else None
    if kind == "string":
        return canonical(value, field.get("format"))
    if kind == "file":
        return value
    return value


def _object_member(member):
    if not isinstance(member, dict):
        return member
    out = {}
    for key, value in member.items():
        if key == "object":
            continue
        out[key] = response_id(response_enum(value))
    return out


def _sort_key(value):
    return json.dumps(value, sort_keys=True, default=str)


def equal(field, desired, current):
    """Whether a desired wire value and a current wire value agree."""
    kind = field["kind"]
    if kind == "float":
        try:
            return (desired is None and current is None) or float(desired) == float(current)
        except (TypeError, ValueError):
            return desired == current
    if kind == "object_list":
        # Members compare on the keys the task gave; NetBox adds derived ones (a port mapping's position).
        desired = sorted(desired or [], key=_sort_key)
        current = sorted(current or [], key=_sort_key)
        if len(desired) != len(current):
            return False
        return all(
            isinstance(d, dict) and isinstance(c, dict) and all(c.get(k) == v for k, v in d.items())
            if isinstance(d, dict) else d == c
            for d, c in zip(desired, current)
        )
    if kind in ("ref_set", "tag_names", "string_set") or field.get("unordered"):
        return sorted(desired or [], key=_sort_key) == sorted(current or [], key=_sort_key)
    if kind == "json":
        if isinstance(desired, dict) and isinstance(current, dict):
            return all(current.get(k) == v for k, v in desired.items()) if field.get("api") == "custom_fields" \
                else desired == current
        return desired == current
    if kind == "string":
        return canonical(desired, field.get("format")) == canonical(current, field.get("format"))
    if kind == "enum" and isinstance(desired, str) and isinstance(current, str):
        return desired == current
    if kind == "int":
        try:
            return int(desired) == int(current)
        except (TypeError, ValueError):
            return desired == current
    return desired == current


def flatten_object(obj):
    """
    An object as netbox.netbox 3.x returned it: a related object becomes its
    ID, a choice its value, a list of related objects their IDs; everything
    else (custom fields, JSON, strings) stays as NetBox sent it.
    """
    if not isinstance(obj, dict):
        return obj
    return {key: _flat(key, value) for key, value in obj.items()}


def _flat(key, value):
    if isinstance(value, dict):
        if "id" in value and key != "custom_fields":
            return value["id"]
        if "value" in value and "label" in value and len(value) <= 3:
            return value["value"]
        return {k: _flat(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_flat(key, v) for v in value]
    return value


def display_value(value):
    """How a value reads in a message: a name over an ID, a short JSON otherwise."""
    if isinstance(value, dict):
        for key in ("display", "name", "slug", "address", "prefix", "id"):
            if key in value:
                return to_text(value[key])
    if isinstance(value, (list, tuple)):
        return ", ".join(display_value(v) for v in value)
    return to_text(value)


def content_type_of(response):
    """
    The content type of a response object, where NetBox says it. A URL such
    as /api/dcim/interfaces/5/ names the endpoint, not the model, so the
    registry is needed to translate; this only reads what is explicit.
    """
    if isinstance(response, dict):
        return response.get("object_type") or response.get("content_type")
    return None
