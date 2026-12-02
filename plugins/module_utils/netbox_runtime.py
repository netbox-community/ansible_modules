# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
The one implementation behind every netbox_* module.

A generated module carries the IR entry for its NetBox model (MODEL) and hands
it, with the task's parameters, to NetBoxModuleRunner. The runner reads the
connected NetBox's version, checks the task against what that version has,
resolves names to IDs, finds the object the task refers to by the model's
identity, compares, and creates, updates or deletes. There is no per-model
code: a behaviour that is wrong for one model is fixed here or in the IR.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import hashlib
import os
import re
import uuid

from ansible.module_utils.basic import env_fallback
from ansible.module_utils.common.text.converters import to_text, to_native
from ansible.module_utils.common.validation import check_type_dict

from ansible_collections.netbox.netbox.plugins.module_utils.netbox_client import (
    NetBoxClient,
    NetBoxError,
    parse_version,
    version_string,
)
from ansible_collections.netbox.netbox.plugins.module_utils.netbox_values import (
    fit_case,
    flatten_object,
    canonical,
    current_wire,
    display_value,
    equal,
    normalise,
    response_enum,
    response_id,
    slugify,
)


def connection_argument_spec():
    """The options every module, and the plugins, take to reach NetBox."""
    return dict(
        netbox_url=dict(type="str", required=False, fallback=(env_fallback, ["NETBOX_API", "NETBOX_URL"])),
        netbox_token=dict(type="str", required=False, no_log=True,
                          fallback=(env_fallback, ["NETBOX_TOKEN", "NETBOX_API_TOKEN"])),
        validate_certs=dict(type="bool", default=True),
        cert=dict(type="path", required=False),
        key=dict(type="path", required=False, no_log=False),
        ca_path=dict(type="path", required=False),
        headers=dict(type="dict", required=False),
        timeout=dict(type="int", default=60, fallback=(env_fallback, ["NETBOX_TIMEOUT"])),
    )


def module_argument_spec(states=("present", "absent")):
    spec = connection_argument_spec()
    spec.update(
        state=dict(type="str", default="present", choices=list(states)),
        query_params=dict(type="list", elements="str", required=False),
        return_format=dict(type="str", default="flat", choices=["flat", "nested"]),
    )
    return spec


class TaskError(Exception):
    """A task the module cannot carry out; the message is for the playbook author."""


COLLECTION = "netbox.netbox"
# The release the names and shapes netbox.netbox 3.x accepted are removed in.
LEGACY_REMOVED_IN = "5.0.0"

# Identity fields that name an object to a person, preferred in messages.
NAME_LIKE = frozenset({
    "name", "slug", "address", "prefix", "cid", "model", "ssid", "username", "vid", "group_id", "asn", "rd",
    "label", "start_address", "key", "email", "title",
})

# Query parameters every list endpoint takes that are not filters.
NOT_FILTERS = frozenset({"limit", "offset", "ordering", "brief", "fields", "omit", "format"})


class Resolver(object):
    """
    Turns what a playbook writes into what the API takes: a name, a slug or
    a dict of filters into an object's ID, a choice's label into its value.
    Every lookup goes through the registry, so the rules are the same for a
    module's own fields and for the far side of a reference.
    """

    def __init__(self, client, registry, version):
        self.client = client
        self.models = registry["models"]
        self.content_types = registry["content_types"]
        self.version = version
        self.cache = {}
        self.deprecations = []  # 3.x names met in dicts of filters, for the module to report

    def model_for_content_type(self, content_type):
        """The model a content type names; a bare type name (site, virtual_machine) is taken too."""
        model = self.content_types.get(content_type)
        if not model and isinstance(content_type, str) and "." not in content_type:
            wanted = content_type.lower().replace("-", "_")
            model = next((n for n, m in self.models.items() if m["type_name"] == wanted), None)
        if not model:
            raise TaskError("%r is not a content type this NetBox has an endpoint for" % content_type)
        return model

    def resolve(self, model_name, value, scope=None, what=None):
        """
        The object `value` names in model_name: an int is an ID, a dict is
        filters, a string is tried against the model's identifying fields.
        `scope` holds the resolved sibling references of the task, used to
        narrow an ambiguous name (an interface named eth0 on this device).
        """
        what = what or self.models[model_name]["type_name"]
        if isinstance(value, bool) or value is None:
            raise TaskError("%s: %r does not name a %s" % (what, value, model_name))
        if isinstance(value, int):
            return {"id": value}
        if isinstance(value, dict):
            if "id" in value and len(value) == 1:
                return {"id": int(value["id"])}
            if "id" in value:
                return self._one(model_name, {"id": value["id"]}, what, value)
            params, post = self.filters_for(model_name, value)
            return self._one(model_name, params, what, value, post, scope)
        text = to_text(value)
        model = self.models[model_name]
        tried = []
        for field in model["lookup"]:
            kind = model["kinds"].get(field)
            if kind == "int" and not re.match(r"^\d+$", text):
                continue
            if field not in model["filters"]:
                continue
            tried.append(field)
            found = self._candidates(model_name, {field: text})
            if not found and field == "slug" and slugify(text) != text:
                # "Test Manufacturer" names the object whose slug is test-manufacturer, as 3.x read it.
                found = self._candidates(model_name, {field: slugify(text)})
            if found:
                return self._disambiguate(model_name, found, what, value, scope)
        if not tried:
            raise TaskError("%s: a %s cannot be named by a string; give its ID or a dict of filters" % (what, model_name))
        raise TaskError("%s: no %s with %s %r" % (what, model["type_name"], " or ".join(tried), text))

    def resolve_polymorphic(self, targets, value, type_field=None, what=None):
        """
        A generic reference: (content_type, id). A dict may say `type`; when
        it does not, the target whose fields cover the dict's keys is used.
        """
        what = what or "assigned object"
        if isinstance(value, dict):
            value = dict(value)
            stated = value.pop("type", None) or value.pop("object_type", None) or value.pop("content_type", None)
            if stated:
                model_name = self.model_for_content_type(stated)
                if targets and model_name not in targets:
                    raise TaskError("%s: %s is not one of %s" % (what, stated, ", ".join(targets)))
                if "object" in value and len(value) == 1:
                    # The object itself, by name, slug or ID, rather than filters.
                    found = self.resolve(model_name, value["object"], what=what)
                    return self.models[model_name]["content_type"], found["id"]
            else:
                fits = [t for t in (targets or []) if set(value) <= set(self.models[t]["kinds"])]
                if len(fits) != 1:
                    if targets:
                        options = "one of %s" % ", ".join(self.models[t]["content_type"] for t in targets)
                    else:
                        options = "a content type such as dcim.site"
                    raise TaskError("%s: say which kind of object with type (%s)" % (what, options))
                model_name = fits[0]
            found = self.resolve(model_name, value, what=what)
            return self.models[model_name]["content_type"], found["id"]
        raise TaskError("%s: give a dict of filters, with type naming the content type where needed" % what)

    def filters_for(self, model_name, lookups, strict=True):
        """
        Query parameters for a dict of lookups on a model's list endpoint,
        resolving references in the dict to IDs. Lookups the endpoint cannot
        filter by are returned separately, to be checked client-side.
        """
        model = self.models[model_name]
        params, post = {}, {}
        legacy = model.get("legacy_aliases") or {}
        for key, value in lookups.items():
            if key in NOT_FILTERS:
                continue
            base = key.split("__")[0]
            if base in legacy and base not in model["kinds"]:
                # A 3.x name inside a dict of filters (vlan_group in a VLAN's filters).
                self.deprecations.append(
                    "%s.%s is the netbox.netbox 3.x name for %s; write %s." % (model["type_name"], base, legacy[base], legacy[base]))
                key = legacy[base] + key[len(base):]
                base = legacy[base]
            kind = model["kinds"].get(base)
            if value is None:
                if base + "_id" in model["filters"]:
                    params[base + "_id"] = "null"
                elif key in model["filters"]:
                    params[key] = "null"
                else:
                    post[base] = None
                continue
            if kind == "ref" and not isinstance(value, dict) or kind == "ref":
                target = model["refs"][base]
                if isinstance(value, list):
                    ids = [self.resolve(target, v, what="%s.%s" % (model["type_name"], base))["id"] for v in value]
                else:
                    ids = self.resolve(target, value, what="%s.%s" % (model["type_name"], base))["id"]
                if base + "_id" in model["filters"]:
                    params[base + "_id"] = ids
                else:
                    post[base] = ids
            elif kind == "polymorphic":
                poly = model["poly"][base]
                content_type, object_id = self.resolve_polymorphic(poly["targets"], value, what=base)
                params[poly["type_field"]] = content_type
                params[poly["id_field"]] = object_id
            elif kind == "enum":
                params[key] = self.resolve_enum(model["enums"][base], value, base)
            elif key in model["filters"] or base in model["filters"] or key.startswith("cf_"):
                params[key] = value
            elif base in model["kinds"]:
                post[base] = value
            elif strict:
                raise TaskError("%s: %r is not a field or filter of %s" % (model["type_name"], key, model_name))
            else:
                params[key] = value
        return params, post

    def resolve_enum(self, enum, value, what):
        """A choice by value, or by the label the NetBox UI shows."""
        if value is None:
            return None
        values = enum["values"]
        if value in values:
            return value
        text = to_text(value).strip()
        lowered = text.lower()
        for candidate in values:
            if to_text(candidate).lower() == lowered:
                return candidate
        for candidate, label in (enum.get("labels") or {}).items():
            if to_text(label).lower() == lowered:
                for v in values:
                    if to_text(v) == candidate:
                        return v
                return int(candidate) if enum.get("base") == "int" else candidate
        if enum.get("base") == "int" and re.match(r"^-?\d+$", text):
            number = int(text)
            if number in values or not enum.get("exhaustive"):
                return number
        if enum.get("exhaustive"):
            raise TaskError("%s: %r is not one of %s" % (what, value, ", ".join(to_text(v) for v in values)))
        return value

    # -- internals --------------------------------------------------------

    def _candidates(self, model_name, params):
        key = (model_name, tuple(sorted((k, to_text(v)) for k, v in params.items())))
        if key not in self.cache:
            model = self.models[model_name]
            self.cache[key] = self.client.list(model["endpoint"], params, limit=50, max_results=50)
        return self.cache[key]

    def _one(self, model_name, params, what, value, post=None, scope=None):
        found = self._candidates(model_name, params)
        if post:
            found = [obj for obj in found if _matches(self.models[model_name], obj, post)]
        if not found:
            raise TaskError("%s: no %s matches %r" % (what, self.models[model_name]["type_name"], value))
        return self._disambiguate(model_name, found, what, value, scope)

    def _disambiguate(self, model_name, found, what, value, scope):
        if len(found) == 1:
            return found[0]
        model = self.models[model_name]
        # Narrow by the task's own references: an interface named eth0 is
        # unique on the device the task also names.
        if scope:
            narrowed = found
            for field, target in model["refs"].items():
                sibling = scope.get(target)
                if sibling is None:
                    continue
                narrowed = [obj for obj in narrowed if response_id(obj.get(field)) == sibling]
            if len(narrowed) == 1:
                return narrowed[0]
            if narrowed:
                found = narrowed
        names = ", ".join(sorted(display_value(obj) + " (id %s)" % obj.get("id") for obj in found[:6]))
        raise TaskError(
            "%s: more than one %s matches %r: %s%s. Give a dict of filters that identifies one, such as its "
            "%s and the object it belongs to, or its ID."
            % (what, model["type_name"], value, names, "..." if len(found) > 6 else "",
               " or ".join(model["lookup"][:2]) or "name")
        )


def _matches(model, obj, post):
    """Client-side check of lookups the list endpoint could not filter by."""
    for field, wanted in post.items():
        kind = model["kinds"].get(field)
        have = obj.get(field)
        if kind == "ref":
            have = response_id(have)
        elif kind == "enum":
            have = response_enum(have)
        elif kind in ("ref_set", "tag_names"):
            have = sorted(response_id(v) for v in have or [])
            wanted = sorted(wanted or [])
        if have != wanted and to_text(have) != to_text(wanted):
            return False
    return True


class NetBoxModuleRunner(object):
    """Runs one task for one model."""

    def __init__(self, module, model, registry, raw_params=None, client=None):
        self.module = module
        self.model = model
        self.registry = registry
        self.params = module.params
        self.data = dict(self.params.get("data") or {})
        # Ansible fills every option it was not given with None, so the
        # task's own text is the only way to tell "clear tenant" from
        # "tenant not mentioned".
        raw = (raw_params or {}).get("data") or {}
        if not isinstance(raw, dict):
            # `data` given as text, JSON or key=value, which Ansible has converted
            # in module.params; the task's own copy is converted the same way.
            raw = check_type_dict(raw)
        aliases = {
            old: entry["field"] for old, entry in (model.get("legacy") or {}).items() if entry["kind"] == "alias"
        }
        self.explicit_nulls = {aliases.get(k, k) for k, v in raw.items() if v is None and aliases.get(k, k) in model["fields"]}
        self.state = self.params.get("state", "present")
        self.check_mode = module.check_mode
        self.result = {"changed": False, "msg": "", "warnings": []}
        self.client = client or self._connect()
        self.version = self._version()
        self.resolver = Resolver(self.client, registry, self.version)
        self.current = None
        self.payload = {}
        self.clears = {}
        self.files = {}
        self.scope = {}

    # -- connection -------------------------------------------------------

    def _connect(self):
        p = self.params
        try:
            return NetBoxClient(
                p.get("netbox_url"), p.get("netbox_token"), validate_certs=p.get("validate_certs", True),
                client_cert=p.get("cert"), client_key=p.get("key"), ca_path=p.get("ca_path"),
                headers=p.get("headers"), timeout=p.get("timeout") or 60,
                user_agent="netbox.netbox Ansible collection",
            )
        except NetBoxError as exc:
            self.module.fail_json(msg=to_native(exc))

    def _version(self):
        try:
            version = self.client.version
        except NetBoxError as exc:
            self.module.fail_json(msg="cannot read NetBox's version: %s" % to_native(exc))
        supported = [parse_version(v) for v in self.registry["netbox_versions"]]
        oldest, newest = self.registry["netbox_versions"][0], self.registry["netbox_versions"][-1]
        if version < supported[0]:
            self.result["warnings"].append(
                "NetBox %s is older than the releases this collection was generated for (%s to %s); fields are "
                "checked against %s, and what %s lacks will be refused by NetBox. For NetBox before %s, use "
                "netbox.netbox 3.x (pin netbox.netbox:<4.0.0 in requirements.yml) until the NetBox upgrade."
                % (version_string(version), oldest, newest, oldest, version_string(version), oldest)
            )
        elif version[:2] > supported[-1][:2]:
            self.result["warnings"].append(
                "NetBox %s is newer than the releases this collection was generated for (%s to %s); fields are "
                "checked against %s. A collection release covering it follows the NetBox release by days; "
                "see docs/netbox-versions.md for what each release changed."
                % (version_string(version), oldest, newest, newest)
            )
        return version

    def _in_version(self, since, until):
        if since and self.version < parse_version(since) and self.version >= parse_version(self.registry["netbox_versions"][0]):
            return False
        if until and self.version > parse_version(until):
            return False
        return True

    def _listed(self, versions):
        """Whether the connected version is in a per-version list, taking the nearest listed series for one it does not know."""
        if versions is None:
            return True
        known = [parse_version(v) for v in versions]
        if self.version in known:
            return True
        if self.version < parse_version(self.registry["netbox_versions"][0]):
            return known[0] == parse_version(self.registry["netbox_versions"][0])
        if self.version > parse_version(self.registry["netbox_versions"][-1]):
            return known[-1] == parse_version(self.registry["netbox_versions"][-1])
        return False

    def fail(self, message):
        self.module.fail_json(msg=message, changed=False)

    # -- the task ---------------------------------------------------------

    def run(self):
        try:
            self._check_model()
            self._apply_legacy()
            self._prepare()
            if self.state == "absent":
                self._absent()
            elif self.state == "new":
                self._new()
            else:
                self._present()
        except (TaskError, NetBoxError) as exc:
            self.fail(to_native(exc))
        for text in sorted(set(self.resolver.deprecations)):
            self._deprecate(text)
        if not self.result["warnings"]:
            del self.result["warnings"]
        self.module.exit_json(**self.result)

    # -- the 3.x names and shapes ------------------------------------------

    def _deprecate(self, text):
        self.module.deprecate(text, version=LEGACY_REMOVED_IN, collection_name=COLLECTION)

    def _apply_legacy(self):
        """
        Turn what netbox.netbox 3.x accepted under `data` into what this
        collection takes, with a deprecation for each. Plain renames are
        aliases in the argument spec and arrive here already renamed; this
        handles the shapes that changed.
        """
        legacy = self.model.get("legacy") or {}
        type_name = self.model["type_name"]
        if self.model.get("legacy_empty_name") == "uuid" and self.data.get("name") == "":
            self.data["name"] = str(uuid.uuid4())
            self._deprecate(
                "%s: an empty name is given a UUID, as 3.x did; name the object, or leave name out for an unnamed one."
                % type_name)
        for name, option in (self.model.get("legacy_options") or {}).items():
            if self.params.get(name) is not None:
                self._deprecate("%s: %s is deprecated: %s." % (type_name, name, option["ignored"]))
        # Ansible hands every option over, given or not; only the given ones matter.
        values = {old: self.data.pop(old) for old in legacy if old in self.data}
        given = [old for old, value in values.items() if value is not None]
        # Keys another entry reads (the content type of a cable end) go with it.
        consumed = {entry.get("type_from") for entry in legacy.values() if entry.get("type_from")}
        for old in given:
            if old in consumed:
                continue
            entry = legacy[old]
            kind = entry["kind"]
            value = values[old]
            if kind == "dropped":
                self.module.warn("%s.%s is ignored: %s" % (type_name, old, entry["reason"]))
                self._deprecate("%s.%s no longer exists in NetBox and is ignored." % (type_name, old))
            elif kind == "wrap":
                self._legacy_set(old, entry["field"], value if isinstance(value, list) else [value])
            elif kind == "polymorphic":
                content_type = entry.get("type") or values.get(entry["type_from"], self.data.pop(entry["type_from"], None))
                if content_type is None:
                    raise TaskError("%s.%s needs %s to say what kind of object it names" % (type_name, old, entry["type_from"]))
                self._legacy_set(old, entry["field"], self._legacy_reference(content_type, value))
            elif kind == "terminations":
                content_type = values.get(entry["type_from"])
                if content_type is None:
                    raise TaskError("%s.%s needs %s" % (type_name, old, entry["type_from"]))
                self._legacy_set(old, entry["field"], [self._legacy_reference(content_type, value)])
            elif kind == "member":
                members = self.data.get(entry["field"]) or [{}]
                members[0][entry["key"]] = value
                self._legacy_set(old, entry["field"], members)
            elif kind == "range":
                ranges = self.data.get(entry["field"]) or [[None, None]]
                ranges[0][0 if entry["end"] == "start" else 1] = value
                self._legacy_set(old, entry["field"], ranges)
            elif kind == "values":
                mapping = entry["values"].get(str(value))
                if mapping is None:
                    raise TaskError("%s.%s: %r is not one of %s" % (type_name, old, value, ", ".join(sorted(entry["values"]))))
                for api, new_value in mapping.items():
                    self.data[api] = new_value
                self._deprecate("%s.%s is the 3.x name for %s; it is now %s." % (
                    type_name, old, " and ".join(sorted(mapping)), ", ".join("%s: %s" % kv for kv in sorted(mapping.items()))))
            elif kind == "allocate":
                when = entry.get("when_option")
                if when and not self.params.get(when):
                    self.module.warn("%s.%s is ignored without %s, as in 3.x" % (type_name, old, when))
                    continue
                allocate_from = dict(self.params.get("allocate_from") or {})
                allocate_from[entry["attribute"]] = value
                self.params["allocate_from"] = allocate_from
                if when and self.state == "present":
                    # 3.x allocated a new one on every run with this option; allocate_from with
                    # state present reuses a matching one, which is not what the playbook expects.
                    self.state = "new"
                    self._deprecate(
                        "%s: %s allocates on every run, as in 3.x; write allocate_from with state: new for that, "
                        "or state: present to reuse a matching %s." % (type_name, when, type_name))
                self._deprecate("%s.%s is the 3.x way to allocate; it is now allocate_from.%s." % (type_name, old, entry["attribute"]))
        for old in given:
            partner = next((o for o, e in legacy.items() if e.get("type_from") == old), None)
            if old in consumed and partner and partner not in given and legacy[old]["kind"] == "consumed":
                self.module.warn("%s.%s is ignored without %s" % (type_name, old, partner))
        # A range left half-open takes 3.x's defaults for the other bound.
        for old, entry in legacy.items():
            if entry["kind"] == "range" and self.data.get(entry["field"]):
                first = self.data[entry["field"]][0]
                index = 0 if entry["end"] == "start" else 1
                if first[index] is None:
                    first[index] = entry["default"]

    def _legacy_set(self, old, field, value):
        self.data[field] = value
        self._deprecate("%s.%s is the netbox.netbox 3.x form of %s; write %s instead." % (self.model["type_name"], old, field, field))

    def _legacy_reference(self, content_type, value):
        """A 3.x object reference (a name, an ID or filters) as a generic-reference dict with its type."""
        model_name = self.resolver.model_for_content_type(content_type)
        content_type = self.registry["models"][model_name]["content_type"]
        if isinstance(value, dict):
            return dict(value, type=content_type)
        found = self.resolver.resolve(model_name, value)
        return {"type": content_type, "id": found["id"]}

    def _check_model(self):
        model = self.model
        if not self._in_version(model.get("since"), model.get("until")):
            raise TaskError("NetBox %s has no %s" % (version_string(self.version), model["type_name"]))
        if model.get("managed_in") and not self._listed(model["managed_in"]):
            raise TaskError("NetBox %s does not let the API manage %s" % (version_string(self.version), model["type_name"]))

    def _field(self, name):
        field = self.model["fields"].get(name)
        if field is None:
            raise TaskError("%s has no field %s" % (self.model["type_name"], name))
        return field

    def _prepare(self):
        """Resolve the task's data into the payload NetBox takes."""
        fields = self.model["fields"]
        unknown = sorted(k for k in self.data if k not in fields)
        if unknown:
            raise TaskError("%s has no field %s" % (self.model["type_name"], ", ".join(unknown)))

        # References first, so a sibling can narrow an ambiguous name.
        order = sorted(self.data, key=lambda k: (fields[k]["kind"] != "ref", k))
        given = {k: v for k, v in self.data.items() if v is not None}
        for name in self.explicit_nulls:
            field = fields[name]
            self._check_available(name, field)
            clear = field.get("clear")
            by_version = field.get("clear_by_version") or {}
            if by_version:
                clear = by_version.get(version_string(self.version), clear)
            if clear == "null":
                self.clears[field["api"]] = None
            elif clear == "empty_string":
                self.clears[field["api"]] = ""
            else:
                raise TaskError(
                    "%s.%s cannot be cleared: NetBox accepts neither null nor an empty value for it"
                    % (self.model["type_name"], name)
                )

        for name in order:
            if name not in given:
                continue
            field = fields[name]
            self._check_available(name, field)
            value = given[name]
            if field["read_only"]:
                raise TaskError("%s.%s is read-only; NetBox sets it" % (self.model["type_name"], name))
            self._resolve_into_payload(name, field, value)

        if self.params.get("allocate_from"):
            self._prepare_allocation()

    def _check_available(self, name, field):
        if not self._in_version(field.get("since"), field.get("until")):
            raise TaskError(
                "%s.%s does not exist on NetBox %s%s" % (
                    self.model["type_name"], name, version_string(self.version),
                    " (it needs %s or later)" % field["since"] if field.get("since") and self.version < parse_version(field["since"]) else "",
                )
            )
        if field.get("writable_in") and not self._listed(field["writable_in"]):
            raise TaskError("%s.%s is read-only on NetBox %s" % (self.model["type_name"], name, version_string(self.version)))

    def _resolve_into_payload(self, name, field, value):
        kind = field["kind"]
        api = field["api"]
        what = "%s.%s" % (self.model["type_name"], name)
        if kind == "ref":
            found = self.resolver.resolve(field["target"], value, scope=self.scope, what=what)
            self.payload[api] = found["id"]
            self.scope.setdefault(field["target"], found["id"])
        elif kind in ("ref_set", "tag_names"):
            if not isinstance(value, list):
                value = [value]
            self.payload[api] = [
                self.resolver.resolve(field["target"], v, scope=self.scope, what=what)["id"] for v in value
            ]
        elif kind == "polymorphic":
            poly = field["polymorphic"]
            stated_type = self.data.get(poly["type_field"])
            if stated_type is not None and not isinstance(value, dict):
                # `scope_type: dcim.site` beside `scope: Test Site`: the type half says what the name is.
                value = {"type": stated_type, "object": value}
            elif stated_type is not None and isinstance(value, dict) and not any(k in value for k in ("type", "object_type", "content_type")):
                value = dict(value, type=stated_type)
            content_type, object_id = self.resolver.resolve_polymorphic(field.get("target"), value, what=what)
            self.payload[poly["type_field"]] = content_type
            self.payload[poly["id_field"]] = object_id
        elif kind == "enum":
            self.payload[api] = self.resolver.resolve_enum(field["enum"], value, what)
            self._check_enum_version(field, self.payload[api], what)
        elif kind == "object_list":
            self.payload[api] = [self._resolve_member(field, member, what) for member in value]
        elif kind == "file":
            path = to_text(value)
            if not os.path.isfile(path):
                raise TaskError("%s: %s is not a file" % (what, path))
            with open(path, "rb") as handle:
                self.files[api] = (os.path.basename(path), handle.read())
        elif kind == "string":
            if field.get("format") == "content_type":
                self.resolver.model_for_content_type(value)
            self.payload[api] = fit_case(normalise(to_text(value), field.get("normalisation")), field.get("validators"))
        elif kind == "int" and field.get("set_with") and isinstance(value, (str, dict)):
            # The ID half of a generic reference, given as a name or filters
            # on the model the type half names.
            type_api = field["set_with"]
            content_type = self.payload.get(type_api) or self.data.get(type_api)
            if not content_type:
                raise TaskError("%s: give %s to say which kind of object %r names" % (what, type_api, value))
            target = self.resolver.model_for_content_type(content_type)
            self.payload[api] = self.resolver.resolve(target, value, what=what)["id"]
        else:
            self.payload[api] = value

    def _resolve_member(self, field, member, what):
        """One dict of an object list, such as a cable termination."""
        if not isinstance(member, dict):
            raise TaskError("%s: each item must be a dict" % what)
        items = field.get("items") or {}
        member = dict(member)
        type_key = next((k for k in items if items[k].get("format") == "content_type"), None)
        id_key = next((k for k in items if k.endswith("_id")), None)
        if type_key and id_key:
            content_type = member.get(type_key) or member.pop("type", None)
            if not content_type:
                raise TaskError("%s: each item needs %s" % (what, type_key))
            target = self.resolver.model_for_content_type(content_type)
            lookups = {k: v for k, v in member.items() if k not in (type_key, id_key)}
            object_id = member.get(id_key)
            if object_id is None and lookups:
                object_id = lookups
            elif object_id is None:
                raise TaskError("%s: each item needs %s or filters that identify the object" % (what, id_key))
            if not isinstance(object_id, int):
                object_id = self.resolver.resolve(target, object_id, what=what)["id"]
            return {type_key: content_type, id_key: object_id}
        for key, item in items.items():
            # A member's own references (a port mapping's rear port) are named like any other.
            if item.get("kind") == "ref" and key in member and not isinstance(member[key], (int, bool)) and member[key] is not None:
                member[key] = self.resolver.resolve(item["target"], member[key], scope=self.scope, what="%s.%s" % (what, key))["id"]
        return member

    def _check_enum_version(self, field, value, what):
        spans = (field.get("enum") or {}).get("values_in") or {}
        versions = spans.get(to_text(value))
        if versions is not None and not self._listed(versions):
            raise TaskError("%s: %r is not a choice on NetBox %s" % (what, value, version_string(self.version)))

    # -- finding the object -----------------------------------------------

    def _identity(self):
        chosen = self.params.get("query_params")
        if chosen:
            fields = list(chosen)
            for name in fields:
                self._field(name)
            return fields, {}
        identity = self.model["identity"] or {"fields": [], "filters": {}}
        return list(identity["fields"]), dict(identity.get("filters") or {})

    def _identity_params(self, names, declared_filters):
        """Query parameters that find the object the task refers to."""
        model = self.model
        params, post, missing = {}, {}, []
        for name in names:
            field = model["fields"][name]
            if not self._in_version(field.get("since"), field.get("until")):
                continue
            api = field["api"]
            kind = field["kind"]
            if kind == "polymorphic":
                poly = field["polymorphic"]
                if poly["type_field"] in self.payload:
                    params[poly["type_field"]] = self.payload[poly["type_field"]]
                    params[poly["id_field"]] = self.payload[poly["id_field"]]
                else:
                    missing.append(name)
                continue
            if api not in self.payload:
                missing.append(name)
                continue
            value = self.payload[api]
            if kind == "ref":
                if api + "_id" in model["filters"]:
                    params[api + "_id"] = value
                else:
                    post[api] = value
            elif kind in ("ref_set", "tag_names", "object_list", "json", "json_list", "int_list",
                          "string_list", "string_set", "string_list_list", "int_list_list"):
                post[api] = value
            elif api in model["filters"]:
                params[api] = value
            else:
                post[api] = value
        for query, path in declared_filters.items():
            value = _path_value(self.payload, path)
            if value is not None:
                params[query] = value
        for name, option in (self.model.get("legacy_options") or {}).items():
            # update_vc_child: an interface named by its chassis master is looked up across the chassis.
            if self.params.get(name) and option.get("identity_filter"):
                for old, new in option["identity_filter"].items():
                    if old in params:
                        params[new] = params.pop(old)
        return params, post, missing

    def _find(self):
        names, declared = self._identity()
        if not names:
            return None
        params, post, missing = self._identity_params(names, declared)
        if not params and not post:
            # None of the identity given: the other fields the task gave say
            # which object it means, as 3.x read a device or a VLAN by its name.
            found = self._find_by_given_fields(exclude=set())
            if len(found) > 1:
                raise TaskError(
                    "more than one %s matches what was given; add %s to say which"
                    % (self.model["type_name"], " and ".join(names)))
            if not found and self.state == "absent" and not self._given_filterable(set()):
                raise TaskError(
                    "%s: give %s to say which object to remove" % (self.model["type_name"], " and ".join(names))
                )
            return found[0] if found else None
        found = self.client.list(self.model["endpoint"], params, limit=100) if params else \
            self.client.list(self.model["endpoint"], {}, limit=1000)
        found = [obj for obj in found if self._matches_identity(obj, post)]
        if not found:
            found = self._find_by_slug_of_name(names)
        if not found and self.state != "absent":
            found = self._find_unassigned(names, declared)
        if len(found) > 1 and missing:
            # An identity field the task left out: the object with nothing
            # there is the one meant (a device with no tenant).
            narrowed = [
                obj for obj in found
                if all(obj.get(self.model["fields"][n]["api"]) in (None, "", []) for n in missing)
            ]
            if len(narrowed) == 1:
                found = narrowed
        if len(found) > 1:
            # The other fields the task gave (a VLAN's name beside its group) may tell them apart.
            narrowed = [obj for obj in found if self._matches_identity(obj, self._given_filterable(set(names)))]
            if len(narrowed) == 1:
                found = narrowed
        if len(found) > 1:
            names_shown = ", ".join(sorted(display_value(obj) + " (id %s)" % obj.get("id") for obj in found[:6]))
            raise TaskError(
                "more than one %s matches: %s. Add %s to data, or set query_params to the fields that identify one."
                % (self.model["type_name"], names_shown, " or ".join(missing) if missing else "more fields")
            )
        return found[0] if found else None

    def _given_filterable(self, exclude):
        """
        The fields the task gave that name an object (a name, an address, a
        reference), other than `exclude`, in wire form: what 3.x looked
        objects up by. Descriptions, statuses and the like are what a task
        sets, not what it means.
        """
        fields = self.model["fields"]
        out = {}
        for name, field in fields.items():
            api = field["api"]
            if name in exclude or api in exclude or api not in self.payload:
                continue
            if (api in NAME_LIKE or field["kind"] == "ref") and not field.get("write_only"):
                out[api] = self.payload[api]
        return out

    def _find_by_given_fields(self, exclude):
        given = self._given_filterable(exclude)
        if not given:
            return []
        params = {}
        for api, value in given.items():
            kind = self.model["fields"][next(n for n, f in self.model["fields"].items() if f["api"] == api)]["kind"]
            if kind == "ref" and api + "_id" in self.model["filters"]:
                params[api + "_id"] = value
            elif api in self.model["filters"] and kind != "ref":
                params[api] = value
        if not params:
            return []
        found = self.client.list(self.model["endpoint"], params, limit=100)
        return [obj for obj in found if self._matches_identity(obj, given)]

    def _find_by_slug_of_name(self, names):
        """
        The object whose slug is the slug of the name given, when the name
        itself matches nothing: `name: test manufacturer two` means Test
        Manufacturer Two, whose slug is test-manufacturer-two, and renames
        it. 3.x found every slugged object this way.
        """
        fields = self.model["fields"]
        slug = next((f for f in fields.values() if f.get("slug_source") and not f["read_only"]), None)
        if slug is None or slug["api"] in self.payload or "slug" not in self.model["filters"]:
            return []
        source = fields.get(slug["slug_source"])
        if source is None or source["api"] not in self.payload or slug["slug_source"] not in names:
            return []
        value = self.payload[source["api"]]
        if not isinstance(value, str) or not value:
            return []
        params = {"slug": slugify(value)}
        # The rest of the identity still has to hold (a location's site).
        for name in names:
            field = fields[name]
            if name == slug["slug_source"] or field["api"] not in self.payload:
                continue
            if field["kind"] == "ref" and field["api"] + "_id" in self.model["filters"]:
                params[field["api"] + "_id"] = self.payload[field["api"]]
            elif field["api"] in self.model["filters"] and field["kind"] not in ("polymorphic",):
                params[field["api"]] = self.payload[field["api"]]
        return self.client.list(self.model["endpoint"], params, limit=100)

    def _find_unassigned(self, names, declared):
        """
        The object the task means when an optional reference in the identity
        (a device's tenant, an address's VRF) is given but the only match has
        none: `name: R1, site: X, tenant: T` on an untenanted R1 assigns the
        tenant rather than making a second R1. Exactly one such object counts;
        with more, the task is told what would tell them apart.
        """
        fields = self.model["fields"]
        namespaces = (self.model.get("identity") or {}).get("namespaces") or []
        optional = [
            n for n in names
            if fields[n]["kind"] == "ref" and not fields[n]["required"] and fields[n]["api"] in self.payload
            and fields[n]["api"] not in namespaces
        ]
        if not optional:
            return []
        params, post, _missing = self._identity_params([n for n in names if n not in optional], declared)
        if not params and not post:
            return []
        found = self.client.list(self.model["endpoint"], params, limit=100) if params else \
            self.client.list(self.model["endpoint"], {}, limit=1000)
        return [
            obj for obj in found
            if self._matches_identity(obj, post) and all(obj.get(fields[n]["api"]) in (None, "", []) for n in optional)
        ]

    def _matches_identity(self, obj, post):
        for api, wanted in post.items():
            field = next(f for f in self.model["fields"].values() if f["api"] == api)
            if not equal(field, wanted, current_wire(field, obj.get(api))):
                return False
        return True

    # -- states -----------------------------------------------------------

    def _label(self):
        """
        How the object is named in messages: its own name, address or the
        like (the first scalar of its identity), as 3.x did; the first
        identity value given otherwise.
        """
        for key in ("name", "slug"):
            # What 3.x called the object: its name as the task gave it (a renamed device by its new name).
            if isinstance(self.data.get(key), str) and self.data[key]:
                return self.data[key]
        names, _filters = self._identity()
        fields = self.model["fields"]
        ordered = sorted(names, key=lambda n: (
            fields.get(n, {}).get("kind") in ("ref", "ref_set", "polymorphic"),
            n not in NAME_LIKE,
            names.index(n),
        ))
        for name in ordered:
            field = fields.get(name) or {}
            value = self.data.get(name)
            if value is None and field.get("kind") == "polymorphic":
                value = self.data.get(field["polymorphic"]["id_field"])
            if value is not None:
                return display_value(value)
        return display_value(self.current) if self.current else ""

    def _noun(self):
        """What messages call the object: the key 3.x used where there is one (services, tags), else the type name."""
        return self.model.get("result_alias") or self.model["type_name"]

    def _report(self, obj):
        """The object in the result, in the shape the task asked for (3.x's flat one unless told otherwise)."""
        shaped = obj if self.params.get("return_format", "flat") == "nested" else flatten_object(obj)
        self.result[self.model["type_name"]] = shaped
        if self.model.get("result_alias"):
            self.result[self.model["result_alias"]] = shaped  # the key 3.x used

    def _absent(self):
        self.current = self._find()
        label = self._label()
        if self.current is None:
            self.result["msg"] = "%s %s already absent" % (self._noun(), label)
            self.result[self.model["type_name"]] = None  # as 3.x reported it
            if self.model.get("result_alias"):
                self.result[self.model["result_alias"]] = None
            return
        if not self.check_mode:
            self.client.delete(self.model["endpoint"], self.current["id"])
        self.result.update(
            changed=True,
            msg="%s %s deleted" % (self._noun(), label),
            diff={"before": {"state": "present"}, "after": {"state": "absent"}},
        )
        self._report(self.current)

    def _present(self):
        if self.params.get("allocate_from"):
            self.current = self._find_allocated()
        else:
            self.current = self._find()
        if self.current is None:
            self._create()
        else:
            self._update()

    def _new(self):
        self._create()

    def _create(self):
        self._derive_slug()
        self._check_required()
        payload = dict(self.payload)
        label = self._label()
        allocate = self.params.get("allocate_from")
        if self.check_mode:
            created = payload
        elif allocate:
            created = self._allocate(payload)
        else:
            created = self.client.create(self.model["endpoint"], payload, files=self.files or None)
        if self.clears and not self.check_mode and created.get("id"):
            # A clear on a new object is a no-op, except where NetBox fills a
            # default the task wants empty.
            pass
        if allocate and isinstance(created, dict):
            allocated = created.get(self.model["allocate_from"]["allocates"])
            label = to_text(allocated) if allocated else label
        self.result.update(
            changed=True,
            msg="%s %s created" % (self._noun(), label or display_value(created)),
            diff={"before": {"state": "absent"}, "after": self._diff_after(payload)},
        )
        self._report(created)

    def _diff_after(self, payload):
        """The diff's after side: what was sent, plus each generic reference as its ID under its own name (as 3.x showed it)."""
        after = dict(payload, state="present")
        for field in self.model["fields"].values():
            poly = field.get("polymorphic")
            if poly and poly["id_field"] in payload:
                after.setdefault(field["api"], payload[poly["id_field"]])
        return after

    def _update(self):
        label = self._label()
        fields = self.model["fields"]
        for name, option in (self.model.get("legacy_options") or {}).items():
            parent = option.get("keep_parent")
            if self.params.get(name) and parent and parent in self.payload:
                # The object was found on another chassis member; it stays there.
                current_parent = current_wire(fields_by_api(fields)[parent], self.current.get(parent))
                if current_parent != self.payload[parent]:
                    self.payload.pop(parent)
        before, after, send = {}, {}, {}
        for field in fields.values():
            api = field["api"]
            if field["kind"] == "polymorphic" or api not in self.payload:
                continue
            desired = self.payload[api]
            current = current_wire(field, self.current.get(api))
            if field.get("write_only"):
                # Never returned, so never comparable. A secret (a password)
                # is sent again only when the task asks for it; anything
                # else write-only is an instruction for creation.
                if field.get("secret") and self.params.get("update_secrets") == "always":
                    send[api] = desired
                    before[api], after[api] = "(not returned by NetBox)", "(sent)"
                continue
            if equal(field, desired, current):
                continue
            if field.get("read_only_on_update"):
                self.result["warnings"].append(
                    "%s.%s is set when the object is created and NetBox ignores a change afterwards" % (self.model["type_name"], api))
                continue
            if api in self.model.get("immutable", []):
                raise TaskError(
                    "%s.%s cannot change on an existing %s (NetBox refuses it); remove the object and create it again"
                    % (self.model["type_name"], api, label))
            before[api] = current  # the wire form: a related object as its ID, as 3.x showed it
            after[api] = desired
            send[api] = desired
        for api, cleared in self.clears.items():
            field = next(f for f in fields.values() if f["api"] == api)
            current = current_wire(field, self.current.get(api))
            if current in (None, "", []) or (cleared == "" and current is None):
                continue
            before[api] = self.current.get(api)
            after[api] = cleared
            send[api] = cleared
        for api in list(send):
            field = next(f for f in fields.values() if f["api"] == api)
            partner = field.get("set_with")
            if partner and partner not in send:
                # NetBox takes the two halves of a generic reference together.
                send[partner] = self.payload.get(partner, current_wire(fields_by_api(fields)[partner], self.current.get(partner)))
        if self.files:
            for api, (filename, content) in self.files.items():
                current_url = to_text(self.current.get(api) or "")
                if self._file_differs(current_url, filename, content):
                    before[api] = self.current.get(api)
                    after[api] = filename
                    send[api] = filename
        if not send:
            self.result["msg"] = "%s %s already exists" % (self._noun(), label)
            self._report(self.current)
            return
        for api in self.model.get("update_requires", []):
            # NetBox's serializer reads these on every write, changed or not.
            if api not in send:
                send[api] = self.payload.get(api, current_wire(fields_by_api(fields)[api], self.current.get(api)))
        updated = dict(self.current, **send)  # in check mode, the object as it would be
        if not self.check_mode:
            files = {k: v for k, v in self.files.items() if k in send} or None
            body = {k: v for k, v in send.items() if k not in self.files}
            updated = self.client.update(self.model["endpoint"], self.current["id"], body, files=files)
        for field in fields.values():
            poly = field.get("polymorphic")
            if poly and poly["id_field"] in after:
                after.setdefault(field["api"], after[poly["id_field"]])
                before.setdefault(field["api"], before.get(poly["id_field"]))
        self.result.update(
            changed=True,
            msg="%s %s updated" % (self._noun(), label),
            diff={"before": before, "after": after},
        )
        self._report(updated)

    def _file_differs(self, current_url, filename, content):
        """
        Whether NetBox's copy of an upload differs from the local file, by
        content; by file name when the copy cannot be fetched. NetBox renames
        what it stores (site_12_front.png), so the name alone proves nothing.
        """
        if not current_url:
            return True
        try:
            body = self.client.request("GET", "", absolute_url=current_url, raw=True)[1]
        except NetBoxError:
            return not current_url.rsplit("/", 1)[-1].endswith(filename)
        return hashlib.sha256(body).hexdigest() != hashlib.sha256(content).hexdigest()

    def _derive_slug(self):
        """A slug the task left out comes from its source, as NetBox's form fills it."""
        for name, field in self.model["fields"].items():
            source = field.get("slug_source")
            if not source or field["api"] in self.payload or field["read_only"]:
                continue
            if not self._in_version(field.get("since"), field.get("until")):
                continue
            source_field = self.model["fields"].get(source)
            value = self.payload.get(source_field["api"]) if source_field else None
            if isinstance(value, str) and value:
                self.payload[field["api"]] = slugify(value)

    def _check_required(self):
        missing = []
        version = version_string(self.version)
        for name, field in self.model["fields"].items():
            if field["read_only"] or not self._in_version(field.get("since"), field.get("until")):
                continue
            required = field["required"] or (field.get("required_in") and self._listed(field["required_in"]))
            if not required:
                continue
            api = field["api"]
            if field["kind"] == "polymorphic":
                api = field["polymorphic"]["id_field"]
            if api in self.payload or api in self.files:
                continue
            if any(s.get("when_sent") for s in field.get("supplied") or []):
                continue
            allocate = self.model.get("allocate_from")
            if allocate and self.params.get("allocate_from") and api in [allocate["allocates"]] + allocate["inherits"]:
                continue
            missing.append(name)
        if missing:
            raise TaskError(
                "creating a %s on NetBox %s needs %s" % (self.model["type_name"], version, ", ".join(sorted(missing)))
            )

    # -- allocation -------------------------------------------------------

    def _prepare_allocation(self):
        spec = self.model.get("allocate_from")
        given = {k: v for k, v in (self.params.get("allocate_from") or {}).items() if v is not None}
        sources = [s for s in spec["sources"] if s["attribute"] in given]
        if len(sources) != 1:
            raise TaskError("allocate_from: give exactly one of %s" % ", ".join(s["attribute"] for s in spec["sources"]))
        source = sources[0]
        if spec["allocates"] in self.payload:
            raise TaskError("give %s or allocate_from, not both" % spec["allocates"])
        self.allocation_source = source
        self.allocation_object = self.resolver.resolve(source["target"], given[source["attribute"]], what="allocate_from." + source["attribute"])
        if "id" in self.allocation_object and len(self.allocation_object) == 1:
            self.allocation_object = self.client.get(self.registry["models"][source["target"]]["endpoint"], self.allocation_object["id"])
        self.allocation_options = {o["attribute"]: given[o["attribute"]] for o in spec["options"] if o["attribute"] in given}
        for option in spec["options"]:
            if option.get("required") and option["attribute"] not in given:
                raise TaskError("allocate_from.%s is required when allocating a %s" % (option["attribute"], self.model["type_name"]))
        for api in spec["inherits"]:
            self.payload.pop(api, None)

    def _find_allocated(self):
        """With state present, an object already in the source that matches the other fields given."""
        source = self.allocation_source
        params = {}
        within = source.get("within_filter")
        if within:
            if within in ("parent", "within", "within_include"):
                params[within] = self.allocation_object.get("prefix") or self.allocation_object.get("display")
            elif within.endswith("_id"):
                params[within] = self.allocation_object["id"]
            else:
                params[within] = self.allocation_object.get("id")
        post = {}
        for field in self.model["fields"].values():
            api = field["api"]
            if api not in self.payload or field["kind"] == "polymorphic":
                continue
            value = self.payload[api]
            if field["kind"] == "ref" and api + "_id" in self.model["filters"]:
                params[api + "_id"] = value
            elif field["kind"] in ("string", "int", "bool", "enum") and api in self.model["filters"] and not field.get("normalisation"):
                params[api] = value
            else:
                post[api] = value
        if not params:
            return None
        found = [obj for obj in self.client.list(self.model["endpoint"], params, limit=100) if self._matches_identity(obj, post)]
        if len(found) > 1:
            raise TaskError(
                "more than one %s in %s matches the fields given; add fields to data that identify one"
                % (self.model["type_name"], display_value(self.allocation_object)))
        return found[0] if found else None

    def _allocate(self, payload):
        spec = self.model["allocate_from"]
        path = self.allocation_source["path"].format(id=self.allocation_object["id"]).strip("/")
        body = dict(payload)
        body.update(self.allocation_options)
        try:
            created = self.client.post(path, [body])
        except NetBoxError as exc:
            if exc.status == spec.get("exhausted_status"):
                raise TaskError("%s has no free %s left" % (display_value(self.allocation_object), spec["allocates"]))
            raise
        if isinstance(created, list):
            created = created[0] if created else {}
        return created


def fields_by_api(fields):
    return {f["api"]: f for f in fields.values()}


def _path_value(payload, path):
    """a_terminations[0].object_type -> payload['a_terminations'][0]['object_type']."""
    value = payload
    for part in re.findall(r"[^.\[\]]+", path):
        if value is None:
            return None
        if part.isdigit() and isinstance(value, list):
            index = int(part)
            value = value[index] if index < len(value) else None
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value


def canonical_version(version):
    return canonical(version, None)
