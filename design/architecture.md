# Architecture

## The problem with the 3.x collection

netbox.netbox 3.x has one hand-written module per NetBox model, 90 of them,
each a thin wrapper over an endpoint with its own copy of the rules for
finding, comparing and writing objects. The rules drifted: some modules
compared tags as sets and others as lists; some could clear a field and
others could not (issue #330, open since 2020); the lookup for a referenced
object sometimes picked the first of several matches (#778 and others). Fields
NetBox added waited for someone to add them to the module, and 42 object
types never got a module at all. The inventory plugin fetched everything in
pages of 50, serially (#1370).

The collection also depended on `pynetbox`, which has to be in the execution
environment, and which Red Hat's certification process would rather not see.

## What this collection does instead

Everything that varies by model is data. NetBox Labs keeps a data model of
every NetBox release, extracted from NetBox's source: each model's fields,
types, choices, constraints, filters and quirks. `tooling/compile_ir.py`
merges the releases in scope into one intermediate representation
(`build/ir.json`), and `tooling/generate.py` renders that into the
collection's generated files. At task time one runtime interprets the
description of its model that each module file carries.

The data models and the IR are not in this repository. The generated files
are, so the collection builds, installs and is tested from a clone;
regenerating them is a maintainer's job.

```
netbox_data_models/4.6.0/4.6.0.yaml ─┐
netbox_data_models/4.7.6/4.7.6.yaml ─┤ compile_ir.py ─► build/ir.json ─► generate.py ─┬► plugins/modules/netbox_*.py
schema/operations.yaml ──────────────┘                                                ├► plugins/module_utils/netbox_registry.py
                                                                                      ├► meta/runtime.yml
tests/integration/fixtures/4.7/*.yml (recorded from the factory) ─────────────────────┴► tests/integration/targets/netbox_*/
tests/integration/fixtures/handwritten/*.yml (what the factory cannot record) ────────┘
```

### The runtime (`plugins/module_utils/`)

- `netbox_client.py`: a REST client over `ansible.module_utils.urls.open_url`.
  It knows about `/api/`, pagination (and proxies that rewrite the `next`
  URL), multipart uploads, error bodies, and nothing about models.
- `netbox_values.py`: normalisation, canonical forms (an address, a MAC, a
  date), and comparison of a desired value with what NetBox returned.
- `netbox_runtime.py`: the task. `Resolver` turns a name, slug, ID or dict of
  filters into an object of the target model, narrowing an ambiguous name by
  the task's other references (a device named `rtr1` in the site the task
  names). `NetBoxModuleRunner` resolves the task's `data` into a payload,
  finds the object by its identity, and creates, updates or deletes, in check
  mode or not, with a diff.

### The registry

`netbox_registry.py` is the IR cut down to what cross-model work needs: every
model's endpoint, content type, the fields a name is looked up by, its
references and their targets, its choices and its filters. The resolver uses
it to follow references; the inventory plugin to walk `site.region`; the
lookup plugin to map a term to an endpoint and to check filters.

### A module file

`DOCUMENTATION`, `EXAMPLES` and `RETURN` for `ansible-doc`; `DATA_OPTIONS`,
the argument spec for `data`, mirroring the documentation; `MODEL`, the IR
entry; and a `main()` of four lines. The EXAMPLES are the recorded fixture
for the model when one exists, so every example has been run.

## Decisions

**Identity, not `query_params`.** 3.x found objects by a per-module list of
query parameters, which playbooks had to know and which failed when a name
was not unique. Here the data model's natural key is the identity, with
`schema/operations.yaml` supplying one where NetBox has none (an IP address
by address and VRF). When more than one object matches, the module says so
and names the fields that would disambiguate. `query_params` remains for
playbooks that address objects differently.

An optional reference in the identity is read as a person reads it. `name:
R1, site: X, tenant: T` where the only R1 at X has no tenant means that R1,
now owned by T (3.x found devices by name alone, so this is also what 3.x
did); a second R1 would almost never be meant. But `address: 10.0.0.1/24,
vrf: blue` where the address exists only in the global table means a second
address, because a VRF is a namespace. `identity_namespaces` in
`schema/operations.yaml` lists the references that are namespaces, with the
reasoning; everything else is ownership or hierarchy and is assigned.
Removal (`state: absent`) always matches exactly.

**The result is the 3.x shape unless asked otherwise.** NetBox returns
related objects nested (`site: {id, name, slug, display, url}`) and choices
as `{value, label}`; 3.x returned pynetbox's serialisation, with a related
object as its ID and a choice as its value, and every 3.x playbook that
reads a result was written against that. The module returns that shape by
default; `return_format: nested` gives the API's. Both are documented in
RETURN. The rule for the whole 3.x boundary: what a 3.x playbook sends is
accepted and what it reads is returned, with a deprecation where the 3.x
form is not the API's, so that migrating is an upgrade and the warnings
are the to-do list.

**3.x names are declared, not coded.** Every name the previous collection
accepted that is not NetBox's own is listed in `schema/operations.yaml`
under `legacy`, as one of ten shapes (an alias, a single value where the
API takes a list, an object named beside its content type, 3.x's one cable
end, and so on). `compile_ir.py` checks each against the data model;
`generate.py` puts the plain aliases in the argument spec as
`deprecated_aliases` and the rest as deprecated raw options; the runtime
applies the shapes in one place before resolution. The table of them is
generated into `docs/netbox-netbox-3.x-names.md`. How much of 3.x this
covers is measured by running the 3.x collection's own integration suite
against this one (`testing/compat3x/`), not estimated.

**References by what a human would write.** `site: fra1` is looked up by
slug, then name; `tenant: Acme Corp` by name; `device: 12` by ID; `device:
{name: rtr1, site: fra1}` by filters. The lookup fields come from the data
model (slug, the natural key, unique fields, name), so a model with no name
gets no name lookup.

**Generic references are one field.** NetBox writes a generic foreign key as
two halves (`assigned_object_type`, `assigned_object_id`) and reads it back
as one nested object. The module takes the object: `assigned_object: {type:
dcim.interface, device: rtr1, name: eth0}`, with `type` left out when the
filters fit exactly one of the kinds the field allows. Where the data model
only states the halves (a contact assignment's `object`, a tunnel
termination's `termination`), `compile_ir.py` makes the object field from the
mapping on the content-type half, open to any content type. The halves stay
writable for playbooks that have the ID.

**Uploads compare by content.** An image attachment's `image` is a path; the
runtime sends it as multipart and, on a rerun, fetches NetBox's copy and
compares bytes, because NetBox renames what it stores. Fields NetBox's
serializer reads on every write whether or not they change (an image
attachment's `object_type`) are listed under `update_requires` in
`schema/operations.yaml` and sent with every PATCH.

**Write-only fields are for creation.** NetBox never returns a user's
`password` or a module's `adopt_components`, so neither can be compared. They
are sent when the object is created. A secret is sent again only when the
task says `update_secrets: always`, which reports a change every run (what
3.x always did); an instruction such as `adopt_components` is never resent,
because NetBox acts on it only at creation.

**Clearing is explicit.** `tenant: null` clears; a field left out is left
alone. Ansible gives a module `None` for both, so the runtime reads the
task's own arguments (`_load_params`) to tell them apart. The data model says
whether NetBox clears a field with `null`, an empty string, or not at all,
and the module reports the last case rather than sending something NetBox
will reject or ignore.

**Comparison is per kind.** Sets of references and tags compare as sets;
addresses, MACs and dates in canonical form; `custom_fields` as a subset (the
task's keys against NetBox's, since NetBox merges them); choices by value with
labels accepted on input.

**Allocation is one option.** `allocate_from` beside `data` names the source
(a prefix, an IP range, a VLAN group, an ASN range) and the runtime POSTs to
NetBox's `available-*` endpoint. With `state: present`, an object already in
the source matching the task's other fields is reused, so the task is
idempotent; `state: new` always allocates. The sources and their filters are
declared in `schema/operations.yaml`.

**Versions are a union.** The IR covers NetBox 4.6 and 4.7 together; a field
carries `since` and `until`. The module reads NetBox's version once and
refuses a field the connected version does not have, naming the version it
needs. A playbook that works on 4.7 says what breaks on 4.6 before anything
is written.

**No pynetbox.** The client is 250 lines over `open_url`, which is what the
execution environment already has. `use_netrc=False` keeps a `~/.netrc` from
replacing the token (#1406); building URLs from the configured base keeps
path-prefixed deployments working (#1408).

**The fake is the test oracle for behaviour; NetBox for truth.**
`tests/unit/fake_netbox.py` answers like NetBox from the registry, so every
module and plugin runs end to end in unit tests in milliseconds. The
integration targets, recorded from the fixture factory, run the same modules
against a real NetBox for every model that the factory can build.
