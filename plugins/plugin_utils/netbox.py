# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
What the lookup and inventory plugins share: a NetBoxClient from plugin
options, and the data-model-driven resolution of a term to an endpoint and
of a filter to something NetBox accepts.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json

from ansible.errors import AnsibleError
from ansible.module_utils.common.text.converters import to_native, to_text

from ansible_collections.netbox.netbox.plugins.module_utils.netbox_client import NetBoxClient, NetBoxError
from ansible_collections.netbox.netbox.plugins.module_utils.netbox_registry import REGISTRY

# Query parameters every list endpoint takes, not recorded per model.
GLOBAL_FILTERS = ("limit", "offset", "ordering", "brief", "fields", "exclude", "omit")


def client_from_options(get_option, user_agent):
    """A NetBoxClient from a plugin's options; names follow the modules'."""
    headers = get_option("headers") or {}
    if isinstance(headers, str):
        try:
            headers = json.loads(headers)
        except ValueError:
            raise AnsibleError("headers must be a dict or JSON text")
    token = get_option("token")
    try:
        return NetBoxClient(
            get_option("api_endpoint"), token, validate_certs=get_option("validate_certs"),
            client_cert=get_option("cert"), client_key=get_option("key"), ca_path=get_option("ca_path"),
            headers=headers, timeout=get_option("timeout") or 60, user_agent=user_agent,
        )
    except NetBoxError as exc:
        raise AnsibleError(to_native(exc))


def endpoint_for_term(term, on_legacy=None):
    """
    The registry model a lookup term names. Terms are endpoint names as the
    API spells them (C(ip-addresses)), with underscores accepted, or
    C(app/endpoint) when the name alone is ambiguous. A term the previous
    collection took (C(interfaces) for device interfaces) still works and is
    reported through `on_legacy(message)` when that is given.
    """
    text = to_text(term).strip().strip("/")
    if not text:
        raise AnsibleError("a NetBox object type is required, such as devices or ip-addresses")
    spelled = text.replace("_", "-")
    legacy = REGISTRY.get("lookup_term_aliases") or {}
    if spelled in legacy:
        if on_legacy:
            on_legacy("the lookup term %s is the netbox.netbox 3.x name for %s; use %s" % (term, legacy[spelled], legacy[spelled]))
        spelled = legacy[spelled]
    matches = []
    for name, model in REGISTRY["models"].items():
        endpoint = model["endpoint"]
        if not endpoint:
            continue
        if spelled == endpoint or spelled == endpoint.split("/", 1)[1]:
            matches.append((name, model))
    if not matches:
        raise AnsibleError(
            "%s is not a NetBox object type this collection knows; use the API's endpoint name, such as "
            "devices, ip-addresses or virtualization/interfaces" % term
        )
    if len(matches) > 1:
        raise AnsibleError(
            "%s is ambiguous: give one of %s" % (term, ", ".join(sorted(m["endpoint"] for _name, m in matches)))
        )
    return matches[0]


def check_filters(model, filters, strict=True):
    """
    Refuse a filter the data model does not list for the endpoint. NetBox
    silently ignores unknown query parameters, which made a typo return
    everything; the data model knows what each endpoint takes.
    """
    if not model:
        return
    allowed = set(model["filters"] or ())
    extensible = model.get("filters_extensible_by")
    unknown = []
    for name in filters:
        base = name.split("__", 1)[0]
        if base in allowed or base in GLOBAL_FILTERS:
            continue
        if extensible == "custom_fields" and base.startswith("cf_"):
            continue
        unknown.append(name)
    if unknown and strict:
        raise AnsibleError(
            "%s does not take the filter%s %s; see %s for what it does"
            % (model["endpoint"], "s" if len(unknown) > 1 else "", ", ".join(unknown),
               "the NetBox API documentation")
        )
    return unknown
