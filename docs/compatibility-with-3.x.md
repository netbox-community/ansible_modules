# Compatibility with netbox.netbox 3.x, measured

The claim that a 3.x playbook runs on 4.x is checked by running the 3.x
collection's own integration suite against this one: its 82 module task
files (every module 3.x tested, each created, duplicated, updated and
deleted, with assertions on the result) and its ten inventory
configurations, each compared with the output 3.x recorded. The suite is
taken from the 3.x repository at `v3.24.0`, pointed at a fresh NetBox, and
seeded with 3.x's own `netbox-deploy.py`; nothing in it is edited beyond
the URL and continuing past a failure so that every task runs.

Run it with `testing/compat3x/run.sh` (`make netbox-up NETBOX_STACK=compat
NETBOX_PORT=8073` first); CI runs it weekly (`compat3x.yml`) and attaches
the report.

## Result

NetBox 4.7.5, suite `v4.5`, collection at the commit this file was last
updated in:

RESULTS_TABLE

A module task counts as passing when the 3.x task ran and did what the 3.x
suite then asserted about it, or when the suite expected it to fail and it
did. An assertion counts when it held as written in 3.x.

## What the remaining differences are

Every failing task and assertion in the report was read. They fall into
these groups, none of which is a 3.x input the collection does not take.

**The test data.** 3.x's seed script writes to the NetBox 4.5 API; on
4.7 four services and one circuit termination are refused (services need
`parent_object_type`, terminations a `termination_type`), so the tasks and
inventory hosts that use them see something different. Objects that the
3.x suite's regression tests create (`issue-242`, the location
`office-building`) are not in the seed, so the inventory configurations
that expect them differ there. Unnamed devices get a random UUID as a host
name in 3.x and `device_<id>` here.

**NetBox 4.7's API.** Interfaces carry `channel_id` and `channels`, services
`port_mappings`, and `display` strings and IDs differ; the inventory
comparison sees these as changes in the verbatim objects it includes.

**Where 4.x is deliberately different.** Each is in the migration guide:

- An allocation whose source does not exist fails the task; 3.x reported
  `changed: false` with a message and carried on.
- `netbox_user` does not resend the password on every run.
- An interface on a virtual chassis member is updated without
  `update_vc_child`; 3.x refused.
- 3.x error texts for options it refused (`contact_group is not available
  in Netbox 4.5`) are not reproduced, because the option is accepted.
- The `msg` of a few modules names the object differently (a contact
  assignment is named by its contact, not `contact -> object`).
- 3.x set `virtual_disks` on a device whose ID matched a virtual machine's;
  the collection sets it on virtual machines only.

## What the suite found, and what changed because of it

The suite was run before any compatibility work and after each change.
It found, in order:

- 23 names under `data` that 3.x accepted and the API does not have, used
  by 19 modules (`device_role`, `vlan_group`, `scope_type` beside a named
  `scope`, `termination_a`, `prefix` on an IP address, `first_available`,
  ...). All are now accepted and deprecated (`docs/netbox-netbox-3.x-names.md`).
- The 3.x result shape: a related object as its ID, a choice as its value.
  The suite asserts on it in nearly every file, and so do playbooks. It is
  now the default; `return_format: nested` gives the API's shape.
- Objects found as 3.x found them: `name: R1, site: X, tenant: T` on an
  untenanted R1 assigns the tenant; `name: test manufacturer two` finds the
  object whose slug is `test-manufacturer-two`; `manufacturer: Test
  Manufacturer` finds the slug `test-manufacturer` even where the name is
  spelt differently; `color: 003EFF` is lowercased as NetBox requires.
- `name: ''` on a device becomes a UUID, as 3.x did.
- 3.x names inside a dict of filters (`vlan: {vlan_group: ...}`).
- The inventory plugin accepted any YAML file naming it, templated a
  `token` given as `{type, value}` and the `query_filters`, took
  `query_filters: ""`, and produced the 3.x host variables, group names,
  hierarchies and defaults (`plurals` and `services` on). The 4.x plugin
  had changed all of these; all are restored, and the configurations now
  differ from 3.x's recorded output only in the test data and the API.
- `compose`, `groups` and `keyed_groups` read the object as NetBox returns
  it (`rack.id`), as in 3.x.
