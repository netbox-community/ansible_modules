# Migrating from netbox.netbox 3.x

Version 4.0.0 is a rewrite. The modules, the inventory plugin and the lookup plugin keep their names and their options, so a 3.x playbook runs unchanged: every name 3.x accepted that is not NetBox's own still works and says what to write instead (`docs/netbox-netbox-3.x-names.md`). This page lists what does change in behaviour, and what to do about it. How well 3.x playbooks run is measured, not assumed: the 3.x collection's own integration suite runs against 4.x (`testing/compat3x/`), and its results are in `docs/compatibility-with-3.x.md`.

## Which collection for which NetBox

| NetBox | Collection |
| --- | --- |
| 4.6 and later | netbox.netbox 4.x |
| 4.0 to 4.5 | netbox.netbox 3.x: pin `netbox.netbox:<4.0.0` in `requirements.yml` until the NetBox upgrade |

The path is: upgrade NetBox to 4.6 or later (the releases NetBox Labs supports), then upgrade the collection. Nothing in a playbook has to change between the two steps; the 3.x collection works on 4.6 and 4.7, and the 4.x collection accepts what 3.x accepted. Against a NetBox older than 4.6, a 4.x module warns, names the collection to use, and carries on with the 4.6 model, so a mistake is loud rather than silent.

## What stays the same

- Module names (`netbox.netbox.netbox_device`), the `netbox_url`, `netbox_token`, `validate_certs`, `cert`, `key`, `data`, `state` and `query_params` options, and the `NETBOX_API` / `NETBOX_TOKEN` environment variables.
- Field names under `data` follow NetBox's API, as before. References are given by name or slug (or ID, or a dict of filters), choices by value or label.
- The return value: `changed`, `msg`, `diff`, and the object under its type name (`device`, `ip_address`, ...) in the shape 3.x returned it (a related object as its ID, a choice as its value). `return_format: nested` on a task returns the API's nested objects instead (`site: {id, name, slug, ...}`, `status: {value, label}`).
- Every 3.x name under `data` that is not NetBox's own (`device_role`, `vlan_group`, `termination_a`, `prefix` on an IP address, ...) and the 3.x module options (`first_available`, `update_vc_child`) still work, with a deprecation warning that says what to write; they go in 5.0.0. The full table is `docs/netbox-netbox-3.x-names.md`.
- An object is found as 3.x found it where that is what a person means: `name: R1, site: X, tenant: T` on an untenanted R1 assigns the tenant rather than creating a second R1.
- `nb_inventory`'s `api_endpoint`, `token`, `query_filters`, `device_query_filters`, `vm_query_filters`, `group_by` names, `compose`, `keyed_groups`, `interfaces`, `services`, `config_context`, `flatten_*`, `hostname_field`, `virtual_chassis_name`, `dns_name`, `ansible_host_dns_name`, `oob_ip_as_primary_ip`, `rename_variables`, `fetch_all`, `max_uri_length`, `headers`, `timeout`.
- `nb_lookup`'s terms (`devices`, `ip-addresses`, ...), `api_filter`, `raw_data`, `plugin`, and the `{key, value}` shape of its results.

## Requirements

- NetBox 4.6 or later. 4.0.0 is generated from the 4.6 and 4.7 data models (`docs/netbox-versions.md` lists what each release changed) and warns when connected to anything else; see above for older NetBox.
- No `pynetbox` or `requests`. The collection uses `ansible-core`'s own HTTP client. Execution environments no longer need those packages.
- ansible-core 2.16 or later; tested on 2.16, 2.18, 2.20 and 2.22.

## Renamed modules

Old names keep working through redirects in `meta/runtime.yml`; update playbooks at leisure.

| 3.x | 4.0 |
| --- | --- |
| `netbox_device_interface` | `netbox_interface` |
| `netbox_device_interface_template` | `netbox_interface_template` |
| `netbox_ipam_role` | `netbox_role` |
| `netbox_user_group` | `netbox_group` |

Forty-six object types that 3.x had no module for have one now (ASN ranges, IP ranges, VLAN translation policies, virtual circuits, IKE/IPsec policies, event rules, notifications, owners, ...). Every module is listed by `ansible-doc -l netbox.netbox`.

## Field changes under `data`

Nothing below has to change for a playbook to run: the 3.x form still works and warns. This is what the warning asks for.

### Allocation

3.x allocated an IP address with `state: new` and `data.prefix`, and a prefix with `first_available: true`. 4.0 has one option for all of it, `allocate_from`, beside `data`; the 3.x form is accepted and deprecated:

```yaml
# 3.x
- netbox.netbox.netbox_ip_address:
    data:
      prefix: 10.0.0.0/24
      dns_name: host.example.com
    state: new

# 4.0
- netbox.netbox.netbox_ip_address:
    data:
      dns_name: host.example.com
    allocate_from:
      prefix: 10.0.0.0/24
```

```yaml
# 3.x
- netbox.netbox.netbox_prefix:
    data:
      parent: 10.0.0.0/16
      prefix_length: 24
    first_available: true

# 4.0
- netbox.netbox.netbox_prefix:
    data: {}
    allocate_from:
      parent: 10.0.0.0/16
      prefix_length: 24
```

With `state: present`, an object already in the source that matches the other fields given (the `dns_name`, say) is used rather than another one allocated, so the task is idempotent. `state: new` always allocates. VLANs allocate from a `vlan_group`, ASNs from an `asn_range`.

### Cables

3.x took one termination per end; NetBox 4 takes lists, and so does 4.0. The 3.x form is accepted (as the first and only termination of each end) and deprecated:

```yaml
# 3.x
- netbox.netbox.netbox_cable:
    data:
      termination_a_type: dcim.interface
      termination_a:
        device: sw1
        name: Ethernet1
      termination_b_type: dcim.interface
      termination_b:
        device: sw2
        name: Ethernet1

# 4.0
- netbox.netbox.netbox_cable:
    data:
      a_terminations:
        - object_type: dcim.interface
          device: sw1
          name: Ethernet1
      b_terminations:
        - object_type: dcim.interface
          device: sw2
          name: Ethernet1
```

### Names 3.x used that are not NetBox's

4.0 uses the field names of the NetBox version it talks to. 3.x had names of its own for many fields (`device_role`, `vlan_group`, `cluster_type`, `tenant_group`, `parent_region`, `prefix_role`, ...), some from NetBox versions long gone (`form_factor`, `rack_group`, `napalm_driver`, `contact_name` on a site). Every one of them still works in 4.0, with a deprecation warning naming the field to write; the full table is `docs/netbox-netbox-3.x-names.md`. The ones most playbooks carry:

| 3.x `data` key | 4.0 `data` key | Module |
| --- | --- | --- |
| `device_role` | `role` | `netbox_device` |
| `virtual_machine_role` | `role` | `netbox_virtual_machine` |
| `vlan_group`, `vlan_role` | `group`, `role` | `netbox_vlan` |
| `tenant_group`, `site_group`, `cluster_group`, `cluster_type`, `circuit_type` | `group`, `group`, `group`, `type`, `type` | the module of the same name |
| `parent_region`, `parent_site_group`, `parent_tenant_group`, `parent_location`, ... | `parent` | hierarchical models |
| `site` on a prefix, VLAN group, cluster or wireless LAN | `scope: {type: dcim.site, name: ...}` (or `scope_type` beside `scope: <name>`) | `netbox_prefix`, `netbox_vlan_group`, `netbox_cluster`, `netbox_wireless_lan` |
| `interface` on an IP address | `assigned_object: {type: dcim.interface, device: ..., name: ...}` | `netbox_ip_address` |
| `device` / `virtual_machine` on a service, `port` | `parent: {type: dcim.device, name: ...}`, `ports: [...]` | `netbox_service` |
| `object_type: site` with `object_name` | `object: {type: dcim.site, name: ...}` | `netbox_contact_assignment` |
| `rack_role`, `rack_group`, `type` | `role`, `location`, `form_factor` | `netbox_rack` |
| `napalm_driver`, `napalm_args`; `asn`, `contact_*` on a site; a provider's `account`, `portal_url` | gone from NetBox; ignored with a warning | `netbox_platform`, `netbox_site`, `netbox_provider` |

Where 3.x's name belonged to a different object, the module says so: `netbox_rack_group` manages the rack groups NetBox 4.6 added, not the rack groups of NetBox 2.x, which are locations (`netbox_location`).

### Clearing a field

3.x could not remove some values (an interface's `untagged_vlan`, a device's `tenant`). In 4.0 a field set to `null` is cleared wherever NetBox allows it, and the module says so when NetBox does not:

```yaml
- netbox.netbox.netbox_interface:
    data:
      device: sw1
      name: Ethernet1
      mode: null
      untagged_vlan: null
```

A field not mentioned is never touched.

### Finding the object

Each module finds the object by its natural identity: a site by `slug` (or `name`), a device by `name` and `site` (and `tenant`), an interface by `device` and `name`, an IP address by `address` and `vrf`, a prefix by `prefix` and `vrf`, a service by `name`, parent and `protocol`, a VRF by `name` and `tenant`. `query_params` overrides this as before. What 3.x did where it matters is kept:

- A name alone finds the one object with that name (`name: R1` with no site), as 3.x looked everything up by name. With an optional owner given that the only match lacks (`tenant: T` on an untenanted R1), the object is updated with it rather than duplicated; a VRF, address or prefix in another VRF or tenant is another object.
- `name: test manufacturer two` finds the object whose slug is `test-manufacturer-two` and renames it; a reference `manufacturer: Test Manufacturer` finds the slug `test-manufacturer` even where the name is spelt differently.
- When more than one object matches, the other naming fields given (a VLAN's `name` beside its `group`) tell them apart; if they still do not, the module fails and says what would, instead of updating the first one it found.
- `state: absent` with an optional identity field left out (a VRF by name where one of that name has a tenant and one has not) removes the one without; 3.x refused as ambiguous.

Allocating from a parent that does not exist fails the task; 3.x reported `changed: false` with a message and carried on.

### Choices

A choice is accepted by value (`1000base-t`) or label (`1000BASE-T`), case-insensitively. A value outside the list is refused before anything is sent, except for choices NetBox lets a deployment extend through `FIELD_CHOICES` (statuses, roles, colours), which are passed through.

### Passwords and other write-only fields

NetBox never returns a user's `password`, so a module cannot tell whether it changed. In 3.x `netbox_user` sent the password on every run and reported a change every time. In 4.0 `netbox_user` sends it when the user is created and leaves it alone afterwards; set `update_secrets: always` on the task to send it on every run (which reports a change every time, as before).

### Tokens

`netbox_token` identifies a token by `user` and `description`, since NetBox 4.6 makes the key and the secret itself. The secret is in the `token` field of the result of the run that created it, and only then.

### Generic references

A field that can point at several kinds of object (an IP address's `assigned_object`, a contact assignment's `object`, a cable's terminations) takes a dict with `type` naming the content type, and the fields that identify the object:

```yaml
- netbox.netbox.netbox_contact_assignment:
    data:
      object: {type: dcim.site, name: fra1}
      contact: Ann Example
      role: Owner
```

`type` can be left out when the filters match exactly one of the kinds the field allows (`assigned_object: {device: rtr1, name: eth0}` is an interface). Setting `object_type` and `object_id` directly still works.

### Image attachments

`netbox_image_attachment` is new; `image` is a path on the control node. A rerun fetches NetBox's copy and compares bytes, so the task is idempotent even though NetBox renames what it stores.

## Inventory plugin

The host variables, the group names and the option defaults are 3.x's: `plurals` and `services` on, `racks` on, `config_context` off, `group_by` names as 3.x spelt them (`sites`, `device_roles`, `manufacturers` with `plurals`; `region`, `site_group`, `location`, `cluster_type`, `is_virtual`, `status`, ...), region and site-group groups holding site groups, site groups holding location groups and hosts. The 3.x collection's own inventory tests (ten configurations compared to recorded output) run against this plugin; what differs is listed in `docs/compatibility-with-3.x.md` and is environmental.

What does change:

| | 3.x | 4.0 |
| --- | --- | --- |
| `follow_redirects` | `urllib2` | `safe`, the safe default of `ansible.module_utils.urls` |
| An unnamed device | a host named with a random UUID, different each run | a host named `device_<id>` |
| Pages | 50 objects per request, one request at a time | `page_size` 1000, `threads` 4 in parallel |
| `query_filters` NetBox does not take | sent, and ignored by NetBox | a warning; an error with `strict: true` |
| Any inventory file name | accepted | accepted (a `.yml` or `.yaml` naming the plugin) |

New: `group_by` also takes a path through a reference (`site.region`, `device_type.manufacturer`, `cluster.type`), named `<path with underscores>_<value>`; `parent_groups` lists the groupings whose object has a parent in NetBox (`role` since NetBox 4.3, `tenant`, `platform`) that should also put the host in its ancestors' groups, nested. Path-prefixed deployments (`https://example.com/netbox`) work: give the full base URL as `api_endpoint`. A `~/.netrc` on the control node no longer overrides the token. `NETBOX_TIMEOUT` in the environment sets the request timeout for every module and plugin.

### ansible-core 2.19 and later

ansible-core 2.19 stopped rendering Jinja2 found in data that inventory plugins return, so a config context holding `{{ inventory_hostname }}` reaches the play verbatim. Set `trust_templates: true` to have it rendered as before 2.19; do so only if everyone who can edit NetBox may run Jinja2 on the control node, as a template can call lookups. Before 2.19 the option changes nothing.

ansible-core 2.19 also warns `Found variable using reserved name 'serial'` and `'tags'`: both are host variables 3.x set and 4.0 keeps, and both are also play keywords. The warning is harmless. To silence it, rename them with `rename_variables` (`pattern: ^serial$`, `repl: netbox_serial`, and likewise for `tags`).

## Lookup plugin

Filters in `api_filter` are checked against the data model for the endpoint, and refused when unknown. `api_filter` also takes a dict. New options: `limit` (page size) and `max_results`. `private_key` and `key_file` (NetBox 2.x secrets) are gone.

Terms are endpoint names (`devices`, `ip-addresses`, `virtualization/interfaces`). The 3.x terms that are not (`interfaces` for device interfaces, `virtualization-interfaces`, `circuit-providers`) still work and are deprecated: write `dcim/interfaces`, `virtualization/interfaces`, `providers`.
