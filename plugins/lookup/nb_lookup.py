# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
name: nb_lookup
author: NetBox Labs (@netboxlabs)
version_added: "0.1.0"
short_description: Queries and returns objects from NetBox
description:
  - Queries NetBox's REST API and returns the objects of one type, optionally filtered.
  - The object types and the filters each takes come from NetBox's data model, so a misspelt filter is an error
    rather than a query that silently returns everything.
  - Needs no Python packages beyond ansible-core.
options:
  _terms:
    description:
      - The NetBox object type to query, as the API names its endpoint, such as V(devices) or V(ip-addresses).
      - Where a name exists in more than one app, prefix it, such as V(virtualization/interfaces).
    required: true
  api_endpoint:
    description:
      - The URL of the NetBox instance, including any path prefix it is served under.
    env:
      - name: NETBOX_API
      - name: NETBOX_URL
    required: true
    type: str
  token:
    description:
      - An API token for NetBox. Some deployments allow unauthenticated reads.
    env:
      - name: NETBOX_TOKEN
      - name: NETBOX_API_TOKEN
    required: false
    type: str
  api_filter:
    description:
      - Filters as the API takes them, either as a dict or as a string of space-separated C(key=value) pairs.
      - A key may carry a lookup, such as C(name__ic=core), and may repeat to match any of several values.
      - Keys are checked against the data model for the endpoint.
    required: false
    type: raw
  plugin:
    description:
      - The NetBox plugin whose endpoint the term names, such as V(netbox_bgp). Filters are not checked for plugins.
    required: false
    type: str
  raw_data:
    description:
      - Return the objects as NetBox returns them. Otherwise each object is wrapped in a dict with C(key) (its ID)
        and C(value) (the object), as previous versions of this plugin did.
    required: false
    default: false
    type: bool
  headers:
    description: Extra HTTP headers to send with every request, as a dict or JSON text.
    env:
      - name: NETBOX_HEADERS
    required: false
    type: raw
  validate_certs:
    description: Whether to verify the NetBox server's TLS certificate.
    default: true
    type: bool
  cert:
    description: Path to a client certificate (PEM) to present to NetBox.
    type: str
    required: false
  key:
    description: Path to the private key for O(cert), if it is in a separate file.
    type: str
    required: false
  ca_path:
    description: Path to a CA certificate bundle to verify NetBox's certificate against.
    type: str
    required: false
  timeout:
    description: Seconds to wait for each request to NetBox.
    type: int
    default: 60
    env:
      - name: NETBOX_TIMEOUT
  limit:
    description: Page size to request; NetBox caps it at its C(MAX_PAGE_SIZE).
    type: int
    default: 0
  max_results:
    description: Stop after this many objects. V(0) returns everything.
    type: int
    default: 0
"""

EXAMPLES = r"""
- name: Every device, as key/value pairs
  ansible.builtin.debug:
    msg: "Device {{ item.value.display }} (ID {{ item.key }}) is a {{ item.value.device_type.model }}"
  loop: "{{ query('netbox.netbox.nb_lookup', 'devices', api_endpoint='https://netbox.example.com', token=netbox_token) }}"

- name: Devices with a role and a tag, as NetBox returns them
  ansible.builtin.debug:
    var: item.name
  loop: >-
    {{ query('netbox.netbox.nb_lookup', 'devices',
             api_filter={'role': 'core-switch', 'tag': 'production'},
             raw_data=true) }}

- name: Filters as a string, with a lookup
  ansible.builtin.set_fact:
    lab_prefixes: "{{ query('netbox.netbox.nb_lookup', 'prefixes', api_filter='description__ic=lab status=active', raw_data=true) }}"

- name: A plugin's endpoint
  ansible.builtin.debug:
    var: item
  loop: "{{ query('netbox.netbox.nb_lookup', 'bgpsession', plugin='netbox_bgp', raw_data=true) }}"
"""

RETURN = r"""
_list:
  description:
    - The objects found. With O(raw_data=false), each is a dict with C(key) (the object's ID) and C(value) (the object).
  type: list
"""

from ansible.errors import AnsibleError
from ansible.module_utils.common.text.converters import to_native, to_text
from ansible.parsing.splitter import parse_kv, split_args
from ansible.plugins.lookup import LookupBase
from ansible.utils.display import Display

from ansible_collections.netbox.netbox.plugins.module_utils.netbox_client import NetBoxError
from ansible_collections.netbox.netbox.plugins.plugin_utils.netbox import (
    check_filters,
    client_from_options,
    endpoint_for_term,
)

display = Display()


def parse_filters(raw):
    """Filters as a dict of name -> value or list of values, from a dict or key=value text."""
    if not raw:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    filters = {}
    for chunk in split_args(to_text(raw)):
        for key, value in parse_kv(chunk).items():
            if key in filters:
                existing = filters[key]
                filters[key] = (existing if isinstance(existing, list) else [existing]) + [value]
            else:
                filters[key] = value
    return filters


class LookupModule(LookupBase):

    def run(self, terms, variables=None, **kwargs):
        self.set_options(var_options=variables, direct=kwargs)
        client = client_from_options(self.get_option, "netbox.netbox nb_lookup")
        filters = parse_filters(self.get_option("api_filter"))
        plugin = self.get_option("plugin")
        raw_data = self.get_option("raw_data")
        limit = self.get_option("limit") or None
        max_results = self.get_option("max_results") or None

        results = []
        for term in terms:
            if plugin:
                path = "plugins/%s/%s" % (plugin.strip("/"), to_text(term).strip("/"))
                model = None
            else:
                name, model = endpoint_for_term(
                    term, on_legacy=lambda text: display.deprecated(text, version="5.0.0", collection_name="netbox.netbox"))
                path = model["endpoint"]
                check_filters(model, filters)
            display.vvvv("nb_lookup: GET %s with %s" % (path, filters))
            try:
                if "id" in filters and not isinstance(filters["id"], list) and len(filters) == 1:
                    objects = [client.get(path, filters["id"])]
                else:
                    objects = client.list(path, filters, limit=limit, max_results=max_results)
            except NetBoxError as exc:
                if plugin and exc.status == 404:
                    raise AnsibleError("%s is not an endpoint of the %s plugin on this NetBox" % (term, plugin))
                raise AnsibleError(to_native(exc))
            if max_results:
                objects = objects[:max_results]
            for obj in objects:
                results.append(obj if raw_data else {"key": obj.get("id"), "value": obj})
        return results
