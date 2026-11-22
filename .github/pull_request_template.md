<!--
A pull request here needs an issue that a maintainer has labelled `accepted`:
the issue is where the behaviour is agreed, the pull request is how it is
delivered. A pull request without one is closed automatically with a pointer
to this note; open the issue first and it will be looked at.

Most of this repository is generated. Do not edit plugins/modules/*.py,
plugins/module_utils/netbox_registry.py, meta/runtime.yml, docs/netbox-versions.md,
docs/netbox-netbox-3.x-names.md or tests/integration/targets/netbox_*/: change
schema/operations.yaml, the IR or tooling/ and run `make generate`. AGENTS.md
explains the layout.
-->

## Accepted issue

Closes #

## What changes

<!-- A sentence or two: the behaviour before, the behaviour after, and why. -->

## How it is tested

<!-- The unit test, integration target or 3.x suite result that shows it. -->

- [ ] `make generate` leaves no diff (`tooling/generate.py --check`)
- [ ] `make test`, `make sanity` and `make lint` pass
- [ ] a changelog fragment is in `changelogs/fragments/`
