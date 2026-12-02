# Contributing

This collection is generated from NetBox's data model, and most of what a
contribution used to mean (a module for a new object type, a field, a
choice) now arrives with the NetBox release that adds it. What remains is
behaviour: how a playbook addresses NetBox, what the inventory and lookup
plugins produce, and the cases where the data model alone does not say
what to do. Those are decided in issues.

## Issues first

Every change starts as an issue, using one of the templates. A new issue
is labelled `needs triage`. A first-responder agent reads it within minutes
and adds what it can find: the documentation that applies, whether the
behaviour reproduces against a test NetBox, related issues and the 3.x
behaviour where that matters. If the report is missing something the
templates ask for, it asks. The agent never decides: it does not change
labels, close issues or accept anything.

A maintainer then moves the issue to one of:

- `accepted`: the behaviour described is wanted, and how it should work is
  agreed in the issue;
- `question`: it is a usage question; it is answered and moved to
  Discussions;
- `wontfix`, with the reason;
- `duplicate`, pointing at the issue it duplicates.

Most accepted issues are fixed by the maintainers, in a day or two for a
bug. The fix comes with a test (a unit test against the in-memory NetBox,
an integration target, or a case in the 3.x compatibility suite), and the
issue is closed when the release that has it is published, with a link to
both.

## Pull requests

A pull request needs an `accepted` issue, referenced as `Closes #<number>`
in its description; a pull request without one is closed automatically
with a note saying so. This is not a wish to keep contributors out. It is
that in a generated collection the right change is usually one line in
`schema/operations.yaml` or a rule in the runtime, and agreeing the
behaviour first saves everyone from a pull request that edits a generated
file or solves one module's case where the rule belongs to all of them.

For an accepted issue you would like to fix yourself:

- Read `AGENTS.md`: what is generated, what is declared, and where a
  behaviour belongs.
- Never edit a generated file (`plugins/modules/*.py`,
  `plugins/module_utils/netbox_registry.py`, `meta/runtime.yml`,
  `docs/netbox-versions.md`, `docs/netbox-netbox-3.x-names.md`,
  `tests/integration/targets/netbox_*/`); change `schema/operations.yaml`
  or the generator in `tooling/`. Regenerating needs the data models NetBox
  Labs keeps of each NetBox release, which are not in this repository, so
  say in the pull request that the generated files need regenerating and a
  maintainer does it before the change is merged. A change to the runtime
  or the plugins needs no regenerating.
- Add the test that shows the behaviour, and a changelog fragment in
  `changelogs/fragments/`.
- Run `make test`, `make sanity` and `make lint`. `make netbox-up` and
  `make integration ARGS="-e targets=netbox_<model>"` run the integration
  target for one model against a real NetBox.

## Prose

Plain and direct: full sentences, no marketing, comments only for what the
code cannot show. Deprecations say what to write instead.

## Where to talk

- Issues: bugs, features, documentation, in this repository.
- Discussions: help with a playbook or an inventory.
- The `#ansible` channel on the [NetDev Community Slack](https://netdev.chat/).
- The [Ansible Forum](https://forum.ansible.com/tag/netbox), tag `netbox`.
