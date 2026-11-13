# Migrating from netbox.netbox 3.x

Version 4.0.0 is a rewrite. The modules, the inventory plugin and the lookup plugin keep their names and most of their options, so a 3.x playbook usually runs unchanged; this page lists what does change, and what to do about it.

## What stays the same

- Module names (`netbox.netbox.netbox_device`), the `netbox_url`, `netbox_token`, `validate_certs`, `cert`, `key`, `data`, `state` and `query_params` options, and the `NETBOX_API` / `NETBOX_TOKEN` environment variables.
- Field names under `data` follow NetBox's API, as before. References are given by name or slug (or ID, or a dict of filters), choices by value or label.
- The return value: `changed`, `msg`, and the object under its type name (`device`, `ip_address`, ...).
- `nb_inventory`'s `api_endpoint`, `token`, `query_filters`, `device_query_filters`, `vm_query_filters`, `group_by` names, `compose`, `keyed_groups`, `interfaces`, `services`, `config_context`, `flatten_*`, `hostname_field`, `virtual_chassis_name`, `dns_name`, `ansible_host_dns_name`, `oob_ip_as_primary_ip`, `rename_variables`, `fetch_all`, `max_uri_length`, `headers`, `timeout`.
- `nb_lookup`'s terms (`devices`, `ip-addresses`, ...), `api_filter`, `raw_data`, `plugin`, and the `{key, value}` shape of its results.

## Requirements

- NetBox 4.6 or later. 3.x supported older NetBox versions; 4.0.0 is generated from the 4.6 and 4.7 data models and warns when connected to anything else.
- No `pynetbox` or `requests`. The collection uses `ansible-core`'s own HTTP client. Execution environments no longer need those packages.
- ansible-core 2.16 or later.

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

### Allocation

3.x allocated an IP address with `state: new` and `data.prefix`, and a prefix with `first_available: true`. 4.0 has one option for all of it, `allocate_from`, beside `data`:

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

3.x took one termination per end; NetBox 4 takes lists, and so does 4.0:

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

### Fields NetBox renamed

4.0 uses the field names of the NetBox version it talks to, and tells you when a name it does not know is used. The ones 3.x playbooks most often carry:

| 3.x `data` key | 4.0 `data` key | Module |
| --- | --- | --- |
| `device_role` | `role` | `netbox_device`, `netbox_virtual_machine` |
| `form_factor` | `type` | `netbox_interface` |
| `site` (on prefixes, VLAN groups, clusters) | `scope_type` and `scope_id`, or `scope: {type: dcim.site, slug: ...}` | `netbox_prefix`, `netbox_vlan_group`, `netbox_cluster`, `netbox_wireless_lan` |
| `group` on a rack | `location` | `netbox_rack` |
| `assigned_object` with `device` and `name` | unchanged; `type: dcim.interface` may be added when the filters alone are ambiguous | `netbox_ip_address`, `netbox_mac_address` |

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

Each module finds the object by its natural identity: a site by `slug` (or `name`), a device by `name` and `site` (and `tenant`), an interface by `device` and `name`, an IP address by `address` and `vrf`, a prefix by `prefix` and `vrf`. `query_params` overrides this as before. When more than one object matches, the module fails and says what would disambiguate, instead of updating the first one it found.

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

Defaults that changed:

| Option | 3.x | 4.0 | Why |
| --- | --- | --- | --- |
| `plurals` | `true` | `false` | Wrapping every host variable in a list was a compatibility measure for a plugin from 2019. Set `plurals: true` to keep it. |
| `services` | `true` | `false` | Fetching every service slowed inventories that never used them. Set `services: true` to keep it. |
| `follow_redirects` | `urllib2` | `safe` | The safe default of `ansible.module_utils.urls`. |
| `page_size` (new) | 50 (NetBox's default) | 1000 | Pages are also fetched concurrently (`threads`, default 4). |

Removed options: `racks` (racks are fetched when something groups by them), `flatten_config_context` and friends stay. `group_by` takes any field or path now (`site.region`, `device_type.manufacturer`); the 3.x names (`region`, `manufacturer`, `cluster_type`, `rack_group`, plurals) are accepted and mean the same. `rack_group` means `rack.location`.

New: `parent_groups` says which group-by fields put a host in its ancestors' groups as well. The default (`region`, `site_group`, `location`) is what 3.x did; add `role` to roll devices in child roles up into their parents' groups, which nested device roles (NetBox 4.3+) make possible.

Filters in `query_filters` are checked against NetBox's data model. One the endpoint does not take is a warning, or an error with `strict: true`; 3.x sent it and NetBox ignored it.

Path-prefixed deployments (`https://example.com/netbox`) work: give the full base URL as `api_endpoint`. A `~/.netrc` on the control node no longer overrides the token.

## Lookup plugin

Filters in `api_filter` are checked against the data model for the endpoint, and refused when unknown. `api_filter` also takes a dict. New options: `limit` (page size) and `max_results`. `private_key` and `key_file` (NetBox 2.x secrets) are gone.

Terms that name an endpoint present in two apps (`interfaces`) must say which: `dcim/interfaces` or `virtualization/interfaces`.
