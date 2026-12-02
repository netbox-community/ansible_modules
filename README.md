# NetBox Ansible Collection (`netbox.netbox`)

Manage [NetBox](https://netboxlabs.com/products/netbox/) from Ansible: one module for every object type NetBox's REST API exposes, an inventory plugin that builds host groups from what NetBox knows, and a lookup plugin for querying anything in it.

## Description

NetBox is the source of truth for networks and infrastructure. This collection lets playbooks read from it and write to it:

- **Modules** (`netbox.netbox.netbox_*`): declare the state of a site, device, interface, prefix, IP address, virtual machine, and 125 other object types. Each module finds the object by its natural identity (a site by slug, an IP address by address and VRF, an interface by device and name), creates or updates it, and reports a diff. References are made by name, slug or filters rather than IDs; choices by value or label; an IP address or prefix can be allocated from a parent instead of chosen.
- **Inventory plugin** (`netbox.netbox.nb_inventory`): devices and virtual machines as hosts, with the host variables and groups the plugin has always produced, plus grouping by fields of related objects (`site.region`, `device_type.manufacturer`) and NetBox's hierarchies (regions, site groups, locations, device roles). Pages are fetched concurrently.
- **Lookup plugin** (`netbox.netbox.nb_lookup`): the objects of any type, with filters checked against NetBox's data model so a misspelt filter is an error rather than a query that returns everything.

The modules are generated from NetBox's own data model, so they match the fields, choices, filters and constraints of the NetBox versions they are built for (currently 4.6 and 4.7), and tell you when a field does not exist on the version you are connected to. A new NetBox release is covered by a collection release days after it ships; [docs/netbox-versions.md](https://github.com/netbox-community/ansible_modules/blob/v4/docs/netbox-versions.md) lists what each NetBox release changed in the API.

**Public preview.** Version 4.0.0 is in preview as `4.0.0-rc.2` until it is released in January 2027: install it with `ansible-galaxy collection install netbox.netbox:==4.0.0-rc.2` (a pre-release is never installed unless asked for by version), run your playbooks and inventories against it, and report anything that behaves differently from 3.x as an [issue](https://github.com/netbox-community/ansible_modules/issues). Until the release, `netbox.netbox` without a version still installs 3.x.

Version 4.0.0 of the collection is a rewrite. Playbooks and inventories written for 3.x run unchanged: every name 3.x accepted still works, with a deprecation warning saying what to write instead, and the 3.x collection's own test suite runs against this one to prove it ([docs/compatibility-with-3.x.md](https://github.com/netbox-community/ansible_modules/blob/v4/docs/compatibility-with-3.x.md)). See [the migration guide](https://github.com/netbox-community/ansible_modules/blob/v4/docs/migrating-from-3.x.md) for what changed in behaviour.

## Requirements

- NetBox 4.6 or later. For NetBox 4.0 to 4.5, pin `netbox.netbox:<4.0.0` (the 3.x collection) until the NetBox upgrade; a 4.x module warns and names it when connected to an older NetBox.
- Python 3.9 or later on the Ansible control node.
- No Python packages beyond `ansible-core`. The collection talks to NetBox through Ansible's own HTTP client, so no `pynetbox` or `requests` is needed in the execution environment.

## Installation

Red Hat customers install certified collections from [Red Hat Ansible Automation Hub](https://console.redhat.com/ansible/automation-hub/repo/published/netbox/netbox/). Configure Automation Hub as a Galaxy server as described in [the Automation Hub documentation](https://docs.redhat.com/en/documentation/red_hat_ansible_automation_platform/latest/html/getting_started_with_automation_hub/index), then install with the Ansible Galaxy command-line tool:

```bash
ansible-galaxy collection install netbox.netbox
```

The same command installs the community release from [Ansible Galaxy](https://galaxy.ansible.com/ui/repo/published/netbox/netbox/).

### Installing from a requirements file

Include the collection in a `requirements.yml` file and install it with `ansible-galaxy collection install -r requirements.yml`:

```yaml
collections:
  - name: netbox.netbox
```

### Installing a specific version

```bash
ansible-galaxy collection install netbox.netbox:==4.0.0
```

### Upgrading

```bash
ansible-galaxy collection install netbox.netbox --upgrade
```

See [using Ansible collections](https://docs.ansible.com/ansible/devel/user_guide/collections_using.html) for more details.

## Use cases

### Populate NetBox from a playbook

```yaml
- hosts: localhost
  connection: local
  gather_facts: false
  module_defaults:
    group/netbox.netbox.netbox:
      netbox_url: https://netbox.example.com
      netbox_token: "{{ lookup('ansible.builtin.env', 'NETBOX_TOKEN') }}"
  tasks:
    - name: The site exists
      netbox.netbox.netbox_site:
        data:
          name: Frankfurt 1
          slug: fra1
          status: active
          region: europe
          tenant: Acme Corp

    - name: The core switch exists in it
      netbox.netbox.netbox_device:
        data:
          name: fra1-core-01
          site: fra1
          device_type: C9300-48P
          role: core-switch
          status: planned
          tags: [production]

    - name: Its uplink is a routed interface with an address from the P2P pool
      netbox.netbox.netbox_interface:
        data:
          device: fra1-core-01
          name: Ethernet1/1
          type: 10gbase-x-sfpp
          description: uplink to fra1-edge-01

    - name: Allocate the address rather than choosing one
      netbox.netbox.netbox_ip_address:
        data:
          dns_name: fra1-core-01-e1-1.example.com
          assigned_object:
            type: dcim.interface
            device: fra1-core-01
            name: Ethernet1/1
        allocate_from:
          prefix: 10.255.0.0/24
```

Every module takes `state: present` (the default) or `state: absent`, works in check mode, and reports a diff with `--diff`. Setting a field to `null` clears it; a field not mentioned is left as it is.

### Build an inventory from NetBox

```yaml
# netbox_inventory.yml
plugin: netbox.netbox.nb_inventory
api_endpoint: https://netbox.example.com
token: "{{ lookup('ansible.builtin.env', 'NETBOX_TOKEN') }}"
query_filters:
  - status: active
group_by:
  - sites
  - region
  - device_roles
  - tags
  - device_type.manufacturer   # a path through a reference
parent_groups:
  - device_roles               # devices in child roles roll up into their parents' groups
compose:
  ansible_network_os: platform.slug
```

```bash
ansible-inventory -i netbox_inventory.yml --graph
```

### Query NetBox in a template or task

```yaml
- name: Every active prefix in the lab VRF
  ansible.builtin.set_fact:
    lab_prefixes: >-
      {{ query('netbox.netbox.nb_lookup', 'prefixes',
               api_filter={'vrf': 'lab', 'status': 'active'},
               raw_data=true) }}
```

### Clear a field, or remove an object

A field set to `null` is cleared, where NetBox allows it; a field left out is untouched. So an interface's untagged VLAN is removed without touching anything else:

```yaml
- name: The interface is no longer an access port
  netbox.netbox.netbox_interface:
    data:
      device: fra1-core-01
      name: Ethernet1/1
      mode: null
      untagged_vlan: null

- name: The old device is gone
  netbox.netbox.netbox_device:
    data:
      name: fra1-old-01
      site: fra1
    state: absent
```

## Testing

The collection is tested on every change against the oldest NetBox release it covers and the newest of each series (4.6.0, 4.6.10 and 4.7.6 today), with ansible-core 2.16, 2.18, 2.20 and 2.22 for sanity and unit tests:

- Unit tests run every module and both plugins against an in-memory NetBox that answers as the real API does.
- Integration tests create, re-run (expecting no change), update, and delete an object of every module against a real NetBox started with `testing/netbox.sh`. Each test is recorded from NetBox's own fixture factory, so it covers every object a model depends on.
- `ansible-test sanity` and `ansible-lint --profile production` run as Red Hat's certification process runs them.
- The previous collection's (3.x) own integration suite, its module tasks and inventory configurations, runs against this collection weekly (`testing/compat3x`); the report is [docs/compatibility-with-3.x.md](https://github.com/netbox-community/ansible_modules/blob/v4/docs/compatibility-with-3.x.md).

Known limitations:

- Object types that NetBox's API does not expose (such as cached values or script results) have no module.
- Allocation (`allocate_from`) is available for IP addresses, prefixes, VLANs and ASNs, the types NetBox has `available-*` endpoints for.

## Contributing

Changes start as issues at [netbox-community/ansible_modules](https://github.com/netbox-community/ansible_modules/issues): a bug report, a feature request or a documentation issue, using the templates. Every new issue gets a first response from an agent that gathers what it can (the documentation that applies, a reproduction, related issues) and asks for anything missing; a maintainer then accepts it or says why not. Pull requests are welcome for accepted issues, and need one. The modules are generated, so a change is usually to `schema/operations.yaml` or the generator rather than a module file; [CONTRIBUTING.md](https://github.com/netbox-community/ansible_modules/blob/v4/CONTRIBUTING.md) and [AGENTS.md](https://github.com/netbox-community/ansible_modules/blob/v4/AGENTS.md) describe the process and the layout.

Discussion happens on the [NetBox community Slack](https://netdev.chat/) in `#ansible`, and on the [Ansible Forum](https://forum.ansible.com/tag/netbox) under the `netbox` tag.

## Support

This collection is maintained by [NetBox Labs](https://netboxlabs.com/).

As Red Hat Ansible Certified Content, this collection is entitled to support through the Ansible Automation Platform (AAP) using the **Create issue** button on the top right corner of its page on Automation Hub. Red Hat customers may open support cases that way. If the collection was obtained from Ansible Galaxy or GitHub, open an issue at [netbox-community/ansible_modules](https://github.com/netbox-community/ansible_modules/issues), or ask on the [Ansible Forum](https://forum.ansible.com/tag/netbox).

NetBox Labs supports the current release of the collection against the NetBox versions it is generated for (listed in [Requirements](#requirements)).

## Release notes and roadmap

The changelog is in [CHANGELOG.rst](https://github.com/netbox-community/ansible_modules/blob/v4/CHANGELOG.rst). Releases follow [semantic versioning](https://semver.org/); a new NetBox release, patch or minor, is covered by a minor release of the collection ([how a release is onboarded](https://github.com/netbox-community/ansible_modules/blob/v4/docs/onboarding-a-netbox-release.md)), and modules, fields and the 3.x names are only removed in a major release, after a deprecation period.

The [Red Hat Ansible Automation Platform Life Cycle](https://access.redhat.com/support/policy/updates/ansible-automation-platform) page describes the support timeline for the platform the collection runs on.

## Related information

- [NetBox documentation](https://netboxlabs.com/docs/netbox/)
- [NetBox REST API](https://netboxlabs.com/docs/netbox/integrations/rest-api/)
- [Ansible collection documentation](https://docs.ansible.com/ansible/latest/collections_guide/index.html)

## License information

GNU General Public License v3.0 or later. See [LICENSE](https://github.com/netbox-community/ansible_modules/blob/v4/LICENSE) for the full text.
