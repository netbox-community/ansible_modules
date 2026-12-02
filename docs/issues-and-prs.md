# The existing issues and pull requests

netbox-community/ansible_modules has 204 open issues and 51 open pull
requests (13 November 2026). Most of them are consequences of the 3.x
design: a hand-written module per model, with its own copy of the logic for
finding, comparing and writing objects, and a dependency on pynetbox. This
page sorts them by what the 4.0 design does about them, so that when 4.0.0
ships each can be closed with a specific answer rather than a wave.

The classification below is from the titles and the design; each issue
should be checked against a 4.0 integration test before it is closed, and
the test kept.

## Resolved by the design

Fixed in 4.0.0 by construction. Close each with a link to the relevant
section of `docs/migrating-from-3.x.md` and the test that covers it.

**Finding objects: "more than one result" (identity and scoping).**
#1551, #1531, #1412, #1397, #1385, #1267, #1237, #1192, #1123, #1030, #778,
#1448 (primary IP in more than one VRF), #1292 (virtual chassis by master),
#1364. The runtime finds objects by their natural key and narrows an
ambiguous name by the task's other references; a match that stays ambiguous
is an error that names what would disambiguate.

**Clearing and phantom changes (comparison).**
#330 (untagged_vlan cannot be removed), #1475 (cannot remove rack), #1159
(LAG not unassigned), #1384 (update removes VLAN IDs), #1604 (selection
custom fields always changed), #1586 and #1376 (mac_address phantom change
on 4.2+), #1581 (contact in several groups), #1486 and #1455 (permissions
object_types order), #1108 and #1051 (custom_fields idempotency), #1274,
#1217, #1015, #1040, #977, #946 (cable idempotency), #1212 (prefix
first_available not idempotent), #980 (allowed_vlan list), #1204 (changing
an IP's mask). `null` clears; sets compare as sets; `custom_fields` compare
as a subset; addresses compare canonically; allocation with `state: present`
reuses a matching object.

**Fields, choices and models the modules did not know.**
#1554 (start_on_boot), #1485 (role on devices), #1449 (airflow choices),
#1463 (tunnel choices), #1396 (front/rear port types), #1339 and #1349 (FHRP
group fields), #1333 (interface template fields), #1322 (rack form_factor,
rack types), #1450 (rack attributes), #1452 (custom field unique), #1135 and
#1210 (custom field UI visibility), #1209 (select custom fields), #1021
(provider parameters), #965 (site asn), #767 (3.2 parameters), #1315
(4.1 query filters), #1570 (vlan_group lookup ignored), #1399 (custom field
choices), #1454 and #982 (custom statuses), #1409 (untagged vlan variable),
#1115 (power outlet template value), #1420 (MAC address device), #1611
(primary_mac_address by ID), #1179 (VM interface by ID), #1068 (bridge),
#1395 (interface on a module), #1453 (wireless on interfaces), #1428, #1029
and #1038 (FHRP group assignment of IPs), #1201 (VRF for VM primary IP).
Every field, choice and filter comes from the data model of the NetBox
versions supported, and choices NetBox lets a deployment extend are passed
through.

**Missing modules.** #1597, #628 (IP range), #1436 (ASN ranges), #743 (ASN),
#1588 (owners), #1523 (saved filters), #1344 (virtual device contexts), #1340
(module bay templates), #1289 (tunnel terminations), #1261 (event rules),
#1360 (rack reservations), #1043 (permissions), #1168 and #1457 (data
sources), #981 (inventory item roles), #769 and #1216 (modules and module
interface templates), #636 (journal entries), #1527 (module type interface
templates). 4.0 has a module for every model NetBox's API exposes for
writing; 42 more than 3.x.

**Lookup plugin.** #1578 and #1422 (terms not recognised), #1400
(ValueError), #1330 (pynetbox not detected), #878 (secretstore plugin), #1122
(filter by IDs), #1127. Terms and filters come from the registry; there is no
pynetbox.

**Inventory plugin.** #1370 (minutes to run), #1600 (proxy), #1534, #1408 and
#1317 (path-based deployments), #1406 (~/.netrc), #1335 (/api/status
warning), #1528 (site_group_names), #1357 (site_group), #1358 (platforms),
#960 (region creates sites), #1451 (racks fetched with racks: false), #1365
(custom field filter), #1170 (expired token not failing), #1589 and #1474
(hierarchical device roles), #1385 (duplicate device names), #1032 (Red Hat
Python), #733 (fetch_all false with prefixes), #1272 (`services` variable
name: now off by default), #1300 (api_endpoint as a variable), #1163 (tags
AND vs OR: documented). Concurrent paging with a configurable page size;
URLs built from the configured base; `use_netrc=False`; grouping by any
path with hierarchies; filters checked against the data model.

**Connection and errors.** #1492 (HTTP against HTTPS reported as changed),
#1290 (redirects), #1381 and #1329 (version string parsing), #1363
(environment variables for modules), #1580 (V2 API tokens: the token is sent
as given), #1552 (validate_certs type).

**Slugs.** #808 (umlauts), #840 (lowercase), #1404 (slug not set as
defined). Slugs are derived with Django's slugify, and a slug given
explicitly is kept.

**Allocation.** #1461 (next IP from an IP range), #1181 (next VLAN from a
group), #1246 (IPs within a range), #787 (prefix by ID), #1299 (duplicate
prefix with another VLAN).

**Housekeeping.** #1606 and #1394 (Automation Hub publishing: release
workflow), #1411 (ansible-core 2.19: CI covers 2.16–2.22; `trust_templates` in the inventory plugin is #1525, with its author credited), #1343 (ansible-
lint warning), #1011 (pytz: not used), #1004, #785 (sanity), #916 (test the
latest NetBox: CI matrix), #955 (booleans in docs), #518 (examples per
module: recorded), #602 (lookup tests), #351, #305, #307, #597, #598, #1380,
#1321, #1521, #1331, #1334, #1338, #1127.

## Still open in 4.0: features to consider

Each needs a decision, and would be a minor release.

- GraphQL as an inventory backend (#566, PR #1618). The REST plugin with
  concurrent pages covers the performance case; GraphQL would let the
  inventory fetch only the fields it uses (#582, #572).
- Inventory host variables: any field as the hostname (#1609, #1305, PR
  #1610), prefix on group names and variables (#959, PR #984), primary IP
  with mask (#931, PR #1293), the primary IP's interface name (#1530, PR
  #1555), virtual chassis members' interfaces (#784), console and power
  ports (#932), rack unit (#792), a VM's device (#852, PR #1169), cluster
  members (#369), an option not to set `ansible_host` (#962), lowercase
  output (#760), device description (#1133, PR #1561). Most are a `compose`
  expression away in 4.0, since the host variables carry the whole object;
  the rest are small additions to `host_vars`.
- `netbox_script` and script execution (#1458, #1277), config template
  rendering (#1447), the branching plugin (#1526), bulk operations (#493),
  changelog messages (#1494), OIDC (#1564), `last_updated` for the cache
  (#1278), `groups` of groups and templated parent groups (#468, #870, #440),
  operators in `compose` (#853), inventory filters for devices vs VMs
  (#471), the interface trace endpoint (#475), raw assigned objects (#486),
  renaming by ID (#793), VM cluster change without recreation (#1473: NetBox
  allows it; check the test), `netbox_circuit_termination` ergonomics
  (#1440), `netbox_prefix` ignoring `vlan` on absent (#836: `state: absent`
  only uses the identity in 4.0, so likely resolved).

## Pull requests

Every open PR is against the 3.x code and cannot merge into 4.0 as written.
For each, the question is whether 4.0 already does what it does.

**Superseded by 4.0** (close with thanks, pointing at the 4.0 equivalent and
its test): #1614 (mac_address on 4.2+), #1612 (ID in dictionary data), #1598
(IP range module), #1596 (start_on_boot), #1599 (parent platform), #1587
(module type profiles), #1584 (VLAN group lookup), #1576 (rack types), #1575
(cable idempotency), #1565 (module bay templates), #1536 (description on
templates), #1520 (sentinel for null: `_load_params` does this), #1519 (rack
airflow and type), #1487 (list to set), #1434 (event rules), #1429 (FHRP
group assignment), #1421, #1348 (FHRP fields), #1136 (custom field UI
visibility), #1103 (unracking: `position: null`), #983 (module module),
#809 (slug parsing), #777 (Accept header), #1569 (action_groups: generated),
#1585 (site groups), #1583 (templated headers: options are templated by
Ansible), #1605 and #1602 (loader.load on 2.19: no loader used), #1601
(pynetbox in inventory: the opposite direction), #1613 (fetch related
objects of selected hosts only: `fetch_all: false` does), #1542, #1301
(api_endpoint variable).

**Features to carry over** (reimplement in 4.0 with the author credited, or
invite a 4.0 PR): #1618 (GraphQL inventory), #1610 (hostname_field paths),
#1561 (description and comments in inventory), #1555 (primary_ip_interface),
#1537 (tenant data), #1347 (templated
device name), #1293 (primary_ip4_netmask), #1169 (cluster device), #984
(group name prefix).

**Documentation PRs** (#1607, #1595, #1573, #1572): fold into the 4.0 docs
where still true.

**Dependency bumps** (#1579, #1577, #1562, #1560, #1549): moot; 4.0 has no
Python dependencies.

## Process

1. Before 4.0.0 is released, run through the "resolved" list and add an
   integration or unit test per issue where none covers it yet.
2. On release, comment on each issue with the test and the migration note,
   label `resolved-in-4.0`, and close after two weeks without objection.
3. Open one tracking issue per feature in "still open", linking the originals,
   and close the originals as duplicates.
4. Close superseded PRs with the pointer; ask authors of carry-over PRs
   whether they would like to port.
