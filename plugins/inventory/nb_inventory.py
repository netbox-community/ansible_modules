# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
name: nb_inventory
author: NetBox Labs (@netboxlabs)
short_description: NetBox inventory source
version_added: "0.1.0"
description:
  - Builds an inventory from the devices and virtual machines in NetBox.
  - Groups are made from any field of a device or virtual machine, and from fields of the objects those refer to
    (such as the region of a device's site), following parent hierarchies where NetBox has them.
  - Pages are fetched concurrently, and the page size is configurable, so large inventories build quickly.
  - Needs no Python packages beyond ansible-core.
extends_documentation_fragment:
  - constructed
  - inventory_cache
options:
  plugin:
    description: Marks this as a source for the C(netbox.netbox.nb_inventory) plugin.
    required: true
    choices: ["netbox.netbox.nb_inventory", "nb_inventory"]
  api_endpoint:
    description: The URL of the NetBox instance, including any path prefix it is served under.
    required: true
    type: str
    env:
      - name: NETBOX_API
      - name: NETBOX_URL
  token:
    description:
      - An API token for NetBox. Some deployments allow unauthenticated reads.
      - "A dict with C(type) and C(value) sends another authorization scheme, such as C(type=Bearer)."
    required: false
    type: raw
    env:
      - name: NETBOX_TOKEN
      - name: NETBOX_API_TOKEN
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
  headers:
    description: Extra HTTP headers to send with every request.
    type: dict
    default: {}
    env:
      - name: NETBOX_HEADERS
  timeout:
    description: Seconds to wait for each request to NetBox.
    type: int
    default: 60
    env:
      - name: NETBOX_TIMEOUT
  follow_redirects:
    description: How redirects are followed; see C(ansible.module_utils.urls.open_url).
    type: str
    default: safe
    choices: [urllib2, all, "yes", safe, none]
  page_size:
    description:
      - Objects per request. NetBox caps it at its C(MAX_PAGE_SIZE) (1000 by default); V(0) asks for everything
        in one request, which a NetBox with C(MAX_PAGE_SIZE=0) allows.
    type: int
    default: 1000
  threads:
    description: How many pages are fetched at once after the first.
    type: int
    default: 4
  devices:
    description: Include devices.
    type: bool
    default: true
  virtual_machines:
    description: Include virtual machines.
    type: bool
    default: true
  query_filters:
    description:
      - Filters for both devices and virtual machines, as a list of single-key dicts or C(key=value) strings, with
        values as the API takes them. Jinja2 templates are evaluated.
      - Filters are checked against NetBox's data model; one an endpoint does not take is an error under
        O(strict), and a warning otherwise.
    type: list
    elements: raw
    default: []
  device_query_filters:
    description: Filters for devices only.
    type: list
    elements: raw
    default: []
  vm_query_filters:
    description: Filters for virtual machines only.
    type: list
    elements: raw
    default: []
  group_by:
    description:
      - What to make groups from, as 3.x named them, V(sites), V(tenants), V(racks), V(tags), V(device_roles),
        V(platforms), V(device_types), V(manufacturers) (or their singulars with O(plurals=false)), V(location),
        V(rack_role), V(region), V(site_group), V(cluster), V(cluster_group), V(cluster_type), V(is_virtual),
        V(services), V(status), V(time_zone), V(utc_offset), V(facility), V(disk), V(memory), V(vcpus),
        V(serial), V(asset_tag). Groups are named C(<grouping>_<value>); region, site group and location
        groups are nested, and hold site groups and hosts as 3.x arranged them.
      - Or a path through a reference (V(site.region), V(device_type.manufacturer), V(cluster.type)), named
        C(<path with underscores>_<value>), with O(parent_groups) nesting where the object has a parent.
    type: list
    elements: str
    default: []
  parent_groups:
    description:
      - For a dotted O(group_by) path that ends in an object with a parent (V(role) since NetBox 4.3, V(tenant.group),
        V(platform)), also put the host in the groups of the object's ancestors, nested under one another.
      - Regions, site groups and locations are always nested, as 3.x nested them; this is for the others.
    type: list
    elements: str
    default: []
  group_names_raw:
    description: Leave the field's name off the group name (V(dc1) rather than V(site_dc1)).
    type: bool
    default: false
  racks:
    description:
      - Fetch racks and locations, for the C(rack), C(rack_role) and C(locations) host variables and the
        C(rack), C(rack_role) and C(location) groupings. Off, none of those are set.
    type: bool
    default: true
  virtual_disks:
    description: Add a virtual machine's disks as C(virtual_disks).
    type: bool
    default: false
  plurals:
    description:
      - Name the group_by options, the groups and the derived host variables in the plural (V(sites),
        V(sites_dc1), a C(sites) host variable) and wrap each derived host variable in a one-element list, as
        3.x did by default. V(false) gives the singular (V(site_dc1), a C(site) host variable).
      - The default stays V(true) in 4.x, so an inventory written for 3.x is unchanged.
    type: bool
    default: true
  hostname_field:
    description: A custom field whose value names the host instead of the device or virtual machine name.
    type: str
    required: false
  virtual_chassis_name:
    description: Name a device in a virtual chassis after the chassis, with host variables from the master.
    type: bool
    default: false
  ansible_host_dns_name:
    description: Set C(ansible_host) from the primary IP's DNS name rather than its address.
    type: bool
    default: false
  oob_ip_as_primary_ip:
    description: Set C(ansible_host) from the out-of-band IP rather than the primary IP.
    type: bool
    default: false
  config_context:
    description: Add the rendered config context as C(config_context). Off by default, since it slows NetBox down.
    type: bool
    default: false
  flatten_config_context:
    description: With O(config_context), add its keys as host variables rather than under C(config_context).
    type: bool
    default: false
  flatten_local_context_data:
    description: Add the keys of C(local_context_data) as host variables.
    type: bool
    default: false
  flatten_custom_fields:
    description: Add custom fields as host variables rather than under C(custom_fields).
    type: bool
    default: false
  interfaces:
    description: Add the host's interfaces, with their IP addresses, as C(interfaces).
    type: bool
    default: false
  services:
    description: Add the host's services as C(services), and allow grouping by them. On by default, as in 3.x.
    type: bool
    default: true
  dns_name:
    description: Add the primary IP's DNS name as C(dns_name).
    type: bool
    default: false
  site_data:
    description: Add the site's full object as C(site) rather than its name.
    type: bool
    default: false
  prefixes:
    description: Add the site's prefixes under C(site.prefixes). Implies O(site_data).
    type: bool
    default: false
  fetch_all:
    description:
      - When adding interfaces, services or IP addresses, fetch all of them at once rather than per batch of
        hosts. Faster for an inventory that covers most of NetBox; slower for a filtered one.
    type: bool
    default: true
  max_uri_length:
    description: With O(fetch_all=false), the longest request URL to build when batching hosts.
    type: int
    default: 4000
  rename_variables:
    description:
      - Rename host variables before they are written. Each entry has a regular expression C(pattern) and
        a C(repl); the first match wins.
    type: list
    elements: dict
    default: []
  trust_templates:
    description:
      - Render Jinja2 expressions found in host variables (a config context holding C({{ inventory_hostname }}),
        say) when a play uses them, as every ansible-core before 2.19 did with all inventory data. From 2.19,
        data an inventory plugin returns is used verbatim unless the plugin marks it as a template.
      - Enable this only if everyone who can edit NetBox may run Jinja2 on the control node; a template
        can call lookups.
    type: bool
    default: false
    version_added: "4.0.0"
"""

EXAMPLES = r"""
# netbox_inventory.yml
plugin: netbox.netbox.nb_inventory
api_endpoint: https://netbox.example.com
token: "{{ lookup('ansible.builtin.env', 'NETBOX_TOKEN') }}"
group_by:
  - site
  - site.region
  - role
  - tags
parent_groups:
  - site.region
  - role
query_filters:
  - status: active
device_query_filters:
  - has_primary_ip: true
compose:
  ansible_network_os: platform.slug
keyed_groups:
  - key: tenant.slug
    prefix: tenant
"""

import datetime
import json
import re
from concurrent.futures import ThreadPoolExecutor

from ansible.errors import AnsibleParserError
from ansible.module_utils.common.text.converters import to_native, to_text
from ansible.plugins.inventory import BaseInventoryPlugin, Cacheable, Constructable
from ansible.utils.display import Display

try:
    from ansible.template import trust_as_template
except ImportError:
    # ansible-core before 2.19 renders templates in any inventory data; there is nothing to mark.
    trust_as_template = None

from ansible_collections.netbox.netbox.plugins.module_utils.netbox_client import NetBoxClient, NetBoxError
from ansible_collections.netbox.netbox.plugins.module_utils.netbox_registry import REGISTRY
from ansible_collections.netbox.netbox.plugins.plugin_utils.netbox import check_filters

display = Display()

HOST_MODELS = {"devices": "NetBoxDevice", "virtual_machines": "NetBoxVirtualMachine"}

# The group_by names that have a plural form, as 3.x named them: with
# `plurals`, the host variable and the group prefix are the plural.
PLURAL_OF = {
    "site": "sites", "tenant": "tenants", "rack": "racks", "tag": "tags", "role": "device_roles",
    "platform": "platforms", "device_type": "device_types", "manufacturer": "manufacturers",
}
SINGULAR_OF = {v: k for k, v in PLURAL_OF.items()}
# 3.x names that mean the same thing.
GROUP_BY_SYNONYMS = {"device_role": "role", "rack_group": "location", "rack_groups": "location"}
# The group_by names whose groups hold other groups rather than hosts: a
# region group holds site groups, a site group holds location groups, and a
# host sits in its location's group or, without one, its site's.
HIERARCHIES = {"region", "site_group", "location"}
# Groupings whose object has a parent in NetBox, for `parent_groups`: the host field and the model.
PARENT_FIELDS = {"role": ("role", "NetBoxDeviceRole"), "tenant": ("tenant", "NetBoxTenant"), "platform": ("platform", "NetBoxPlatform")}
# Every group_by name 3.x knew, besides the plural-capable ones above and the hierarchies.
PLAIN_GROUP_BY = {
    "status", "cluster", "cluster_group", "cluster_type", "is_virtual", "services", "rack_role",
    "time_zone", "utc_offset", "facility", "disk", "memory", "vcpus", "serial", "asset_tag",
}


def filter_items(raw):
    """Filters as (name, value) pairs from the list form the options take."""
    pairs = []
    if isinstance(raw, str):
        # 3.x configurations wrote `query_filters: ""` for none.
        raw = [raw] if raw.strip() else []
    for item in raw or []:
        if isinstance(item, dict):
            for key, value in item.items():
                pairs.append((to_text(key), value))
        elif isinstance(item, str) and "=" in item:
            key, _sep, value = item.partition("=")
            pairs.append((key.strip(), value.strip()))
        else:
            raise AnsibleParserError("a query filter is a dict or key=value text, not %r" % (item,))
    params = {}
    for key, value in pairs:
        if isinstance(value, str) and "," in value:
            value = [v.strip() for v in value.split(",")]
        if key in params:
            existing = params[key]
            existing = existing if isinstance(existing, list) else [existing]
            params[key] = existing + (value if isinstance(value, list) else [value])
        else:
            params[key] = value
    return params


def group_key(value):
    """What a value contributes to a group name."""
    if isinstance(value, dict):
        for key in ("slug", "value", "name", "display", "id"):
            if value.get(key) not in (None, ""):
                return to_text(value[key])
        return None
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return to_text(value)


def ref_id(value):
    if isinstance(value, dict):
        return value.get("id")
    return value


class InventoryModule(BaseInventoryPlugin, Constructable, Cacheable):

    NAME = "netbox.netbox.nb_inventory"

    def verify_file(self, path):
        # Any YAML file naming this plugin, as 3.x took it; the auto plugin
        # reads the `plugin` key, so no file name convention is forced.
        return super(InventoryModule, self).verify_file(path) and path.endswith((".yml", ".yaml"))

    # -- fetching ------------------------------------------------------------

    def templated(self, name):
        """
        An option with any Jinja in it rendered, including inside a dict or
        list (a token given as C({type, value}) with lookups in both, filters
        built from variables), as 3.x rendered these.
        """
        value = self.get_option(name)
        if self.templar is None or value is None:
            return value
        self.templar.available_variables = self._vars
        return self.templar.template(value, fail_on_undefined=False)

    def _client(self):
        token = self.templated("token")
        headers = self.get_option("headers") or {}
        if isinstance(headers, str):
            headers = json.loads(headers)
        try:
            return NetBoxClient(
                self.get_option("api_endpoint"), token, validate_certs=self.get_option("validate_certs"),
                client_cert=self.get_option("cert"), client_key=self.get_option("key"),
                ca_path=self.get_option("ca_path"), headers=headers, timeout=self.get_option("timeout"),
                user_agent="netbox.netbox nb_inventory", follow_redirects=self.get_option("follow_redirects"),
            )
        except NetBoxError as exc:
            raise AnsibleParserError(to_native(exc))

    def fetch(self, model_name, params=None):
        """Every object of a model, fetching pages after the first concurrently."""
        model = REGISTRY["models"][model_name]
        path = model["endpoint"]
        params = dict(params or {})
        page_size = self.get_option("page_size")
        params["limit"] = page_size if page_size is not None else 1000
        first = self.client.request("GET", path, params)[1]
        if isinstance(first, list):
            return first
        results = list(first.get("results") or [])
        count = first.get("count", len(results))
        if len(results) >= count or not first.get("next") or not results:
            return results
        step = len(results)
        offsets = list(range(step, count, step))
        display.vv("nb_inventory: %s has %d objects; fetching %d more pages" % (path, count, len(offsets)))

        def page(offset):
            page_params = dict(params, offset=offset)
            return self.client.request("GET", path, page_params)[1].get("results") or []

        threads = max(1, self.get_option("threads") or 1)
        with ThreadPoolExecutor(max_workers=threads) as pool:
            for chunk in pool.map(page, offsets):
                results.extend(chunk)
        return results

    def lookup(self, model_name):
        """All objects of a model by ID, fetched once."""
        if model_name not in self.lookups:
            self.lookups[model_name] = {obj["id"]: obj for obj in self.fetch(model_name)}
        return self.lookups[model_name]

    def fetch_for_hosts(self, model_name, host_filter, host_ids):
        """Objects related to a set of hosts, all at once or in batches by URL length."""
        if self.get_option("fetch_all"):
            return self.fetch(model_name)
        results = []
        batch, length = [], 0
        max_length = self.get_option("max_uri_length")
        for host_id in sorted(host_ids):
            piece = len("&%s=%d" % (host_filter, host_id))
            if batch and length + piece > max_length:
                results.extend(self.fetch(model_name, {host_filter: batch}))
                batch, length = [], 0
            batch.append(host_id)
            length += piece
        if batch:
            results.extend(self.fetch(model_name, {host_filter: batch}))
        return results

    # -- paths through references --------------------------------------------

    def follow(self, host_model, obj, path):
        """
        The value at a dotted path from a host, reading nested objects from
        the lookups where the host's own copy is only a summary.
        """
        model_name = host_model
        model = REGISTRY["models"][model_name]
        value = obj
        parts = path.split(".")
        for i, part in enumerate(parts):
            if not isinstance(value, dict):
                return None, None
            if part not in model["kinds"]:
                if i == 0 and any(part in REGISTRY["models"][m]["kinds"] for m in HOST_MODELS.values()):
                    return None, None  # a field of the other kind of host
                raise AnsibleParserError("%s has no field %s (in group_by %s)" % (model["type_name"], part, path))
            kind = model["kinds"].get(part)
            value = value.get(part)
            if value is None:
                return None, None
            if kind == "ref":
                model_name = model["refs"][part]
                if i < len(parts) - 1 or model_name in self.hierarchical:
                    # the host carries a summary; the path or the hierarchy needs the whole object
                    full = self.lookup(model_name).get(ref_id(value))
                    value = full if full is not None else value
                model = REGISTRY["models"][model_name]
            elif kind in ("ref_set", "tag_names"):
                return value, model["refs"][part]
            else:
                model_name = None
        return value, model_name

    def ancestors(self, model_name, obj):
        """The object and its parents, nearest first, following the model's parent field."""
        chain = []
        seen = set()
        table = self.lookup(model_name)
        current = table.get(ref_id(obj), obj if isinstance(obj, dict) else None)
        while isinstance(current, dict) and current.get("id") not in seen:
            seen.add(current.get("id"))
            chain.append(current)
            parent = current.get("parent")
            if parent is None:
                break
            current = table.get(ref_id(parent))
        return chain

    # -- what the previous plugin exposed --------------------------------------

    def plural(self):
        return bool(self.get_option("plurals"))

    def pluralised(self, value):
        """A single-valued host variable, wrapped in a list when `plurals` is on, as 3.x did."""
        return [value] if self.plural() else value

    def var_name(self, singular):
        return PLURAL_OF.get(singular, singular) if self.plural() else singular

    def group_prefix(self, grouping):
        """The prefix a group_by name puts on its groups: the plural with `plurals`, as 3.x named them."""
        singular = SINGULAR_OF.get(grouping, grouping)
        return PLURAL_OF.get(singular, singular) if self.plural() else singular

    def group_name(self, grouping, value):
        """
        A group's name as 3.x made it: C(<grouping>_<value>); a true boolean
        is the grouping alone and a false one no group; a service is named
        C(service_<name>); a status its value.
        """
        if isinstance(value, bool):
            return self.group_prefix(grouping) if value else None
        if grouping == "services":
            value, grouping = value.get("name"), "service"
        if grouping == "status" and isinstance(value, dict):
            value = value.get("value")
        if value in (None, ""):
            return None
        if isinstance(value, dict):
            value = value.get("slug") or value.get("name") or value.get("display") or value.get("id")
        if self.get_option("group_names_raw"):
            return to_text(value)
        return "%s_%s" % (self.group_prefix(grouping), to_text(value))

    def group_by_names(self):
        """The group_by entries, each as (name as given, canonical singular name or dotted path)."""
        out = []
        for raw in self.get_option("group_by") or []:
            name = to_text(raw)
            canonical = GROUP_BY_SYNONYMS.get(name, SINGULAR_OF.get(name, name))
            if "." not in canonical and canonical not in PLURAL_OF and canonical not in HIERARCHIES \
                    and canonical not in PLAIN_GROUP_BY:
                raise AnsibleParserError(
                    "group_by %r is not a host attribute (%s) or a path through one (site.region)"
                    % (name, ", ".join(sorted(set(PLURAL_OF) | HIERARCHIES | PLAIN_GROUP_BY))))
            out.append((name, canonical))
        return out

    def chain_of(self, model_name, obj):
        """Slugs of an object and its parents, nearest first, following the model's parent field."""
        return [item.get("slug") or item.get("name") for item in self.ancestors(model_name, obj) if isinstance(item, dict)]

    def site_of(self, host):
        site = host.get("site")
        return self.lookup("NetBoxSite").get(ref_id(site)) if isinstance(site, dict) else None

    def rack_of(self, host):
        rack = host.get("rack")
        if not isinstance(rack, dict) or not self.get_option("racks"):
            return None
        return self.lookup("NetBoxRack").get(ref_id(rack), rack)

    def cluster_of(self, host):
        cluster = host.get("cluster")
        return self.lookup("NetBoxCluster").get(ref_id(cluster), cluster) if isinstance(cluster, dict) else None

    def device_type_of(self, host):
        device_type = host.get("device_type")
        if not isinstance(device_type, dict):
            return None
        if not isinstance(device_type.get("manufacturer"), dict):
            device_type = self.lookup("NetBoxDeviceType").get(ref_id(device_type), device_type)
        return device_type

    def utc_offset_of(self, site):
        """A site's UTC offset as 3.x named it: V(plus_2), V(minus_5)."""
        zone = site.get("time_zone") if site else None
        if isinstance(zone, dict):
            zone = zone.get("value")
        if not zone:
            return None
        try:
            from zoneinfo import ZoneInfo
            seconds = datetime.datetime.now(ZoneInfo(zone)).utcoffset().total_seconds()
        except Exception:  # pylint: disable=broad-except
            return None
        hours = round(seconds / 3600)
        return "minus_%d" % -hours if hours < 0 else "plus_%d" % hours

    def attribute(self, name, host_model, host):
        """
        A host attribute by its singular group_by name, as 3.x computed it:
        slugs for references, lists of slugs up a hierarchy, the raw value
        otherwise. None when the host has none.
        """
        virtual = host_model == "NetBoxVirtualMachine"
        if name == "site":
            site = host.get("site")
            if not isinstance(site, dict):
                return None
            if self.get_option("site_data") or self.get_option("prefixes"):
                full = dict(self.site_of(host) or site)
                if self.get_option("prefixes"):
                    full["prefixes"] = self.site_prefixes.get(site["id"], [])
                return full
            return site.get("slug")
        if name in ("tenant", "platform", "role"):
            value = host.get(name)
            return value.get("slug") if isinstance(value, dict) else None
        if name == "device_type":
            value = host.get("device_type")
            return value.get("slug") if isinstance(value, dict) else None
        if name == "manufacturer":
            device_type = self.device_type_of(host)
            manufacturer = device_type.get("manufacturer") if device_type else None
            return manufacturer.get("slug") if isinstance(manufacturer, dict) else None
        if name == "tag":
            return [t.get("slug") if isinstance(t, dict) else t for t in host.get("tags") or []]
        if name == "rack":
            rack = host.get("rack")
            return rack.get("name") if isinstance(rack, dict) and self.get_option("racks") else None
        if name == "rack_role":
            rack = self.rack_of(host)
            role = rack.get("role") if rack else None
            return role.get("slug") if isinstance(role, dict) else None
        if name == "region":
            site = self.site_of(host)
            return self.chain_of("NetBoxRegion", site.get("region")) if site and site.get("region") else []
        if name == "site_group":
            site = self.site_of(host)
            return self.chain_of("NetBoxSiteGroup", site.get("group")) if site and site.get("group") else []
        if name == "location":
            location = host.get("location")
            if not self.get_option("racks"):
                return None
            return self.chain_of("NetBoxLocation", location) if isinstance(location, dict) else []
        if name == "status":
            return host.get("status")
        if name == "cluster":
            cluster = host.get("cluster")
            return cluster.get("name") if isinstance(cluster, dict) else None
        if name in ("cluster_type", "cluster_group"):
            cluster = self.cluster_of(host)
            value = cluster.get(name.split("_")[1]) if cluster else None
            return value.get("slug") if isinstance(value, dict) else None
        if name == "is_virtual":
            return virtual
        if name == "services":
            return self.services.get((host_model, host["id"])) if self.get_option("services") else None
        if name in ("time_zone", "facility"):
            site = self.site_of(host)
            value = site.get(name) if site else None
            if isinstance(value, dict):
                value = value.get("value")
            return value.replace("/", "_") if name == "time_zone" and isinstance(value, str) else value
        if name == "utc_offset":
            return self.utc_offset_of(self.site_of(host))
        if name in ("disk", "memory", "vcpus", "serial", "asset_tag"):
            return host.get(name)
        return None

    def host_vars(self, host_model, host):
        """
        The host variables the previous plugin set, in the shapes it set
        them: references as slugs (lists of one with `plurals`), the
        hierarchies as lists of slugs, status as NetBox returns it.
        """
        hv = {}
        virtual = host_model == "NetBoxVirtualMachine"
        primary = host.get("primary_ip")
        if isinstance(primary, dict) and primary.get("address"):
            hv["ansible_host"] = primary["address"].split("/")[0]
        dns = self.dns_name_of(host_model, host)
        if self.get_option("ansible_host_dns_name") and dns:
            hv["ansible_host"] = dns
        for key in ("primary_ip4", "primary_ip6", "oob_ip"):
            value = host.get(key)
            if isinstance(value, dict) and value.get("address"):
                hv[key] = value["address"].split("/")[0]
        if hv.get("oob_ip") and self.get_option("oob_ip_as_primary_ip"):
            hv["ansible_host"] = hv["oob_ip"]

        for key in ("disk", "memory", "vcpus", "status", "serial", "asset_tag"):
            value = host.get(key) if key != "status" else host.get("status")
            if key in host and (value is not None or key == "status"):
                hv[key] = value
        # As in 3.x, a null context is a host variable only with plurals on (as [null]).
        if self.get_option("config_context") and "config_context" in host:
            context = host.get("config_context")
            if self.get_option("flatten_config_context") and isinstance(context, dict):
                hv.update(context)
            elif context is not None or self.plural():
                hv["config_context"] = self.pluralised(context)
        if "local_context_data" in host:
            local = host.get("local_context_data")
            if self.get_option("flatten_local_context_data") and isinstance(local, dict):
                hv.update(local)
            elif local is not None or self.plural():
                hv["local_context_data"] = self.pluralised(local)
        custom = {k: v for k, v in (host.get("custom_fields") or {}).items() if v is not None}
        if self.get_option("flatten_custom_fields"):
            hv.update(custom)
        else:
            hv["custom_fields"] = custom
        for singular in ("site", "tenant", "role", "platform", "device_type", "manufacturer", "rack"):
            value = self.attribute(singular, host_model, host)
            if value is not None:
                hv[self.var_name(singular)] = self.pluralised(value)
        hv["tags"] = self.attribute("tag", host_model, host)
        hv["regions"] = self.attribute("region", host_model, host)
        hv["site_groups"] = self.attribute("site_group", host_model, host)
        groupings = {canonical for _name, canonical in self.group_by_names()}
        for name in ("rack_role", "cluster", "cluster_group", "cluster_type", "time_zone", "utc_offset", "facility"):
            if name in ("time_zone", "utc_offset", "facility") and name not in groupings:
                continue  # 3.x computed these only when grouping by them
            value = self.attribute(name, host_model, host)
            if value is not None:
                hv[name] = value
        if virtual and host.get("device") is not None:
            hv["cluster_device"] = host.get("device")
        if self.get_option("racks"):
            locations = self.attribute("location", host_model, host)
            if locations is not None:
                hv["locations"] = locations
        hv["is_virtual"] = virtual
        if self.get_option("services"):
            hv["services"] = self.services.get((host_model, host["id"]), [])
        if self.get_option("virtual_disks") and virtual:
            hv["virtual_disks"] = self.virtual_disks.get(host["id"], [])
        if self.get_option("interfaces"):
            interface_model = "NetBoxInterface" if not virtual else "NetBoxVMInterface"
            interfaces = []
            for interface in self.interfaces.get((interface_model, host["id"]), []):
                interface = dict(interface)
                interface["ip_addresses"] = self.interface_ips.get((interface_model, interface["id"]), [])
                interface["tags"] = [t.get("slug") if isinstance(t, dict) else t for t in interface.get("tags") or []]
                interfaces.append(interface)
            hv["interfaces"] = interfaces
        if dns and (self.get_option("interfaces") or self.get_option("dns_name") or self.get_option("ansible_host_dns_name")):
            hv["dns_name"] = dns
        return hv

    def dns_name_of(self, host_model, host):
        primary = host.get("primary_ip")
        if not isinstance(primary, dict) or not self.ip_lookup:
            return None
        address = self.ip_lookup.get(primary.get("id"))
        return (address or {}).get("dns_name") or None

    def rename(self, hv):
        rules = self.get_option("rename_variables") or []
        if not rules:
            return hv
        out = {}
        for key, value in hv.items():
            for rule in rules:
                if re.match(rule["pattern"], key):
                    key = re.sub(rule["pattern"], rule["repl"], key)
                    break
            out[key] = value
        return out

    def trusted(self, value):
        """`value` with every string marked as a template Ansible may render (O(trust_templates))."""
        if trust_as_template is None:
            return value
        if isinstance(value, str):
            return trust_as_template(value)
        if isinstance(value, dict):
            return {key: self.trusted(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.trusted(item) for item in value]
        return value

    # -- groups --------------------------------------------------------------

    def add_group_once(self, name):
        if name not in self.groups_made:
            self.groups_made[name] = self.inventory.add_group(name)
        return self.groups_made[name]

    def add_hierarchy_groups(self, hosts):
        """
        The site, location, region and site group groups 3.x made before any
        host: every site has a group; a location's group is a child of its
        parent's or of its site's; a region's or site group's is a child of
        its parent's and holds the groups of its sites.
        """
        groupings = {canonical for _name, canonical in self.group_by_names()}
        wanted = groupings & (HIERARCHIES | {"site"})
        if not wanted:
            return
        self.site_groups_made = {}
        for site_id, site in self.lookup("NetBoxSite").items():
            self.site_groups_made[site_id] = self.add_group_once(self.group_name("site", site.get("slug")))
        if "location" in groupings and self.get_option("racks"):
            self.location_groups_made = self.nested_groups("location", "NetBoxLocation")
            for location_id, location in self.lookup("NetBoxLocation").items():
                if location.get("parent"):
                    continue
                site_group = self.site_groups_made.get(ref_id(location.get("site")))
                if site_group:
                    self.inventory.add_child(site_group, self.location_groups_made[location_id])
        for grouping, model_name, site_key in (("region", "NetBoxRegion", "region"), ("site_group", "NetBoxSiteGroup", "group")):
            if grouping not in groupings:
                continue
            made = self.nested_groups(grouping, model_name)
            for site_id, site in self.lookup("NetBoxSite").items():
                parent = ref_id(site.get(site_key))
                if parent in made:
                    self.inventory.add_child(made[parent], self.site_groups_made[site_id])

    def nested_groups(self, grouping, model_name):
        made = {}
        table = self.lookup(model_name)
        for object_id, obj in table.items():
            made[object_id] = self.add_group_once(self.group_name(grouping, obj.get("slug") or obj.get("name")))
        for object_id, obj in table.items():
            parent = ref_id(obj.get("parent"))
            if parent in made:
                self.inventory.add_child(made[parent], made[object_id])
        return made

    def add_groups(self, hostname, host_model, host):
        for name, canonical in self.group_by_names():
            if canonical in HIERARCHIES or canonical == "site":
                continue  # made and filled by the hierarchy
            if "." in canonical:
                self.add_path_groups(hostname, host_model, host, name, canonical)
                continue
            if canonical in PARENT_FIELDS and set(self.get_option("parent_groups") or []) & {name, canonical, PARENT_FIELDS[canonical][1]}:
                self.add_rolled_up_groups(hostname, host, canonical)
                continue
            values = self.attribute(canonical, host_model, host)
            if values is None or values == []:
                continue
            for value in values if isinstance(values, list) else [values]:
                group = self.group_name(canonical, value)
                if group:
                    self.inventory.add_child(self.add_group_once(group), hostname)
        location = host.get("location")
        if getattr(self, "location_groups_made", None) and isinstance(location, dict) and ref_id(location) in self.location_groups_made:
            self.inventory.add_child(self.location_groups_made[ref_id(location)], hostname)
        elif getattr(self, "site_groups_made", None) and isinstance(host.get("site"), dict):
            site_group = self.site_groups_made.get(ref_id(host["site"]))
            if site_group:
                self.inventory.add_child(site_group, hostname)

    def add_rolled_up_groups(self, hostname, host, canonical):
        """A grouping whose object has a parent (a device role since NetBox 4.3), with the host in every ancestor's group."""
        field, model_name = PARENT_FIELDS[canonical]
        value = host.get(field)
        if not isinstance(value, dict):
            return
        chain = self.ancestors(model_name, value)
        names = [self.group_name(canonical, item) for item in chain]
        for group in names:
            if group:
                self.inventory.add_child(self.add_group_once(group), hostname)
        for child, parent in zip(names, names[1:]):
            if child and parent:
                self.inventory.add_child(self.add_group_once(parent), self.add_group_once(child))

    def add_path_groups(self, hostname, host_model, host, name, path):
        """Groups from a dotted path (site.region, device_type.manufacturer), this collection's extension."""
        value, target = self.follow(host_model, host, path)
        if value is None:
            return
        prefix = path.replace(".", "_")
        roll_up = set(self.get_option("parent_groups") or []) & {name, path, path.split(".")[-1]}
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict) and target in self.hierarchical and roll_up:
                chain = self.ancestors(target, item)
                names = [self.group_name(prefix, group_key(a)) for a in chain]
                for group in names:
                    self.inventory.add_child(self.add_group_once(group), hostname)
                for child, parent in zip(names, names[1:]):
                    self.inventory.add_child(self.add_group_once(parent), self.add_group_once(child))
            else:
                group = self.group_name(prefix, group_key(item))
                if group:
                    self.inventory.add_child(self.add_group_once(group), hostname)

    # -- the inventory -------------------------------------------------------

    def hostname_for(self, host_model, host):
        field = self.get_option("hostname_field")
        if field:
            value = (host.get("custom_fields") or {}).get(field)
            if value:
                return to_text(value)
        if host_model == "NetBoxDevice" and self.get_option("virtual_chassis_name") and host.get("virtual_chassis"):
            chassis = host["virtual_chassis"]
            if chassis.get("name"):
                return chassis["name"]
        name = host.get("name")
        if not name:
            # 3.x gave an unnamed device a random UUID each run; a stable name serves better.
            return "%s_%s" % (REGISTRY["models"][host_model]["type_name"], host["id"])
        return name

    def filters_for(self, kind):
        params = filter_items(self.templated("query_filters"))
        params.update(filter_items(self.templated("device_query_filters" if kind == "devices" else "vm_query_filters")))
        if not self.get_option("config_context"):
            params["exclude"] = "config_context"
        model = REGISTRY["models"][HOST_MODELS[kind]]
        unknown = check_filters(model, params, strict=False)
        if unknown:
            message = "%s does not take the filter(s) %s" % (model["endpoint"], ", ".join(unknown))
            if self.get_option("strict"):
                raise AnsibleParserError(message)
            display.warning(message + "; NetBox will ignore them")
        return params

    def collect(self):
        """Everything from NetBox the inventory needs, as one cacheable structure."""
        hosts = {}
        for kind, model_name in HOST_MODELS.items():
            if not self.get_option(kind):
                continue
            hosts[model_name] = self.fetch(model_name, self.filters_for(kind))

        self.lookups = {}
        self.hierarchical = {
            name for name, model in REGISTRY["models"].items() if model["refs"].get("parent") == name
        }
        # Hosts carry a summary of their site, cluster, rack and location; the
        # region, site group, cluster type, rack role and location hierarchy
        # host variables need the whole objects, as 3.x fetched them.
        self.lookup("NetBoxSite")
        self.lookup("NetBoxRegion")
        self.lookup("NetBoxSiteGroup")
        if hosts.get("NetBoxVirtualMachine") or any(h.get("cluster") for h in hosts.get("NetBoxDevice", [])):
            self.lookup("NetBoxCluster")
        else:
            self.lookups["NetBoxCluster"] = {}
        if self.get_option("racks"):
            self.lookup("NetBoxLocation")
            if any(h.get("rack") for h in hosts.get("NetBoxDevice", [])):
                self.lookup("NetBoxRack")
            else:
                self.lookups["NetBoxRack"] = {}
        if any(not isinstance((h.get("device_type") or {}).get("manufacturer"), dict) for h in hosts.get("NetBoxDevice", [])):
            self.lookup("NetBoxDeviceType")
        if any(isinstance(h.get("virtual_chassis"), dict) and "master" not in h["virtual_chassis"] for h in hosts.get("NetBoxDevice", [])):
            self.lookup("NetBoxVirtualChassis")  # a NetBox whose brief chassis lacks the master
        for name, canonical in self.group_by_names():
            if "." in canonical:
                for host_model, objects in hosts.items():
                    for host in objects[:1]:
                        self.follow(host_model, host, canonical)  # fetch the lookups a path needs, and validate it

        device_ids = {h["id"] for h in hosts.get("NetBoxDevice", [])}
        vm_ids = {h["id"] for h in hosts.get("NetBoxVirtualMachine", [])}
        self.interfaces, self.interface_ips, self.services, self.site_prefixes = {}, {}, {}, {}
        self.ip_lookup, self.virtual_disks = {}, {}
        if self.get_option("interfaces"):
            if device_ids:
                for interface in self.fetch_for_hosts("NetBoxInterface", "device_id", device_ids):
                    self.interfaces.setdefault(("NetBoxInterface", ref_id(interface.get("device"))), []).append(interface)
            if vm_ids:
                for interface in self.fetch_for_hosts("NetBoxVMInterface", "virtual_machine_id", vm_ids):
                    self.interfaces.setdefault(("NetBoxVMInterface", ref_id(interface.get("virtual_machine"))), []).append(interface)
        if self.get_option("interfaces") or self.get_option("dns_name") or self.get_option("ansible_host_dns_name"):
            addresses = []
            if self.get_option("fetch_all") or not (device_ids or vm_ids):
                addresses = self.fetch("NetBoxIPAddress")
            else:
                if device_ids:
                    addresses.extend(self.fetch_for_hosts("NetBoxIPAddress", "device_id", device_ids))
                if vm_ids:
                    addresses.extend(self.fetch_for_hosts("NetBoxIPAddress", "virtual_machine_id", vm_ids))
            for address in addresses:
                self.ip_lookup[address["id"]] = address
                owner_type = address.get("assigned_object_type")
                owner_model = REGISTRY["content_types"].get(owner_type)
                if owner_model in ("NetBoxInterface", "NetBoxVMInterface"):
                    self.interface_ips.setdefault((owner_model, address.get("assigned_object_id")), []).append(address)
        if self.get_option("services"):
            for service in self.fetch("NetBoxService") if self.get_option("fetch_all") else (
                    self.fetch_for_hosts("NetBoxService", "device_id", device_ids)
                    + self.fetch_for_hosts("NetBoxService", "virtual_machine_id", vm_ids)):
                parent_model = REGISTRY["content_types"].get(service.get("parent_object_type"))
                if parent_model in HOST_MODELS.values():
                    self.services.setdefault((parent_model, service.get("parent_object_id")), []).append(service)
        if self.get_option("virtual_disks") and vm_ids:
            for disk in self.fetch("NetBoxVirtualDisk") if self.get_option("fetch_all") else \
                    self.fetch_for_hosts("NetBoxVirtualDisk", "virtual_machine_id", vm_ids):
                self.virtual_disks.setdefault(ref_id(disk.get("virtual_machine")), []).append(disk)
        if self.get_option("prefixes"):
            for prefix in self.fetch("NetBoxPrefix"):
                scope_id = prefix.get("scope_id") if prefix.get("scope_type") == "dcim.site" else None
                if scope_id is None and isinstance(prefix.get("site"), dict):
                    scope_id = prefix["site"]["id"]
                if scope_id is not None:
                    self.site_prefixes.setdefault(scope_id, []).append(prefix)

        return {
            "hosts": hosts,
            "lookups": self.lookups,
            "interfaces": {"%s:%s" % k: v for k, v in self.interfaces.items()},
            "interface_ips": {"%s:%s" % k: v for k, v in self.interface_ips.items()},
            "services": {"%s:%s" % k: v for k, v in self.services.items()},
            "site_prefixes": self.site_prefixes,
            "ip_lookup": self.ip_lookup,
            "virtual_disks": self.virtual_disks,
        }

    def restore(self, data):
        def unkey(table):
            out = {}
            for key, value in table.items():
                model, _sep, object_id = key.partition(":")
                out[(model, int(object_id))] = value
            return out

        self.lookups = {name: {int(k): v for k, v in table.items()} for name, table in data["lookups"].items()}
        self.interfaces = unkey(data["interfaces"])
        self.interface_ips = unkey(data["interface_ips"])
        self.services = unkey(data["services"])
        self.site_prefixes = {int(k): v for k, v in data["site_prefixes"].items()}
        self.ip_lookup = {int(k): v for k, v in data["ip_lookup"].items()}
        self.virtual_disks = {int(k): v for k, v in (data.get("virtual_disks") or {}).items()}
        self.hierarchical = {
            name for name, model in REGISTRY["models"].items() if model["refs"].get("parent") == name
        }
        return data["hosts"]

    def populate(self, hosts):
        self.groups_made = {}
        self.site_groups_made = {}
        self.location_groups_made = {}
        strict = self.get_option("strict")
        trust = self.get_option("trust_templates")
        self.add_hierarchy_groups(hosts)
        for host_model, objects in hosts.items():
            for host in objects:
                chassis = host.get("virtual_chassis") if host_model == "NetBoxDevice" else None
                if isinstance(chassis, dict):
                    # A virtual chassis is one host, its master; the other members are not hosts (as in 3.x).
                    master = ref_id(chassis.get("master"))
                    if master is None:
                        full = self.lookup("NetBoxVirtualChassis").get(ref_id(chassis))
                        master = ref_id((full or {}).get("master"))
                    if master is not None and master != host["id"]:
                        continue
                hostname = self.hostname_for(host_model, host)
                self.inventory.add_host(hostname)
                hv = self.rename(self.host_vars(host_model, host))
                for key, value in hv.items():
                    self.inventory.set_variable(hostname, key, self.trusted(value) if trust else value)
                # compose, groups and keyed_groups read the object as NetBox returns it, as in 3.x
                self._set_composite_vars(self.get_option("compose"), host, hostname, strict=strict)
                self._add_host_to_composed_groups(self.get_option("groups"), host, hostname, strict=strict)
                self._add_host_to_keyed_groups(self.get_option("keyed_groups"), host, hostname, strict=strict)
                self.add_groups(hostname, host_model, host)

    def parse(self, inventory, loader, path, cache=True):
        super(InventoryModule, self).parse(inventory, loader, path)
        self._read_config_data(path)
        self.client = self._client()
        self.lookups = {}
        cache_key = self.get_cache_key(path)
        use_cache = self.get_option("cache") and cache
        data = None
        if use_cache:
            try:
                data = self._cache[cache_key]
            except KeyError:
                data = None
        if data is None:
            try:
                data = self.collect()
            except NetBoxError as exc:
                raise AnsibleParserError(to_native(exc))
            if self.get_option("cache"):
                self._cache[cache_key] = data
            hosts = data["hosts"]
        else:
            hosts = self.restore(data)
        self.populate(hosts)
