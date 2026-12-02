# Version compatibility

## NetBox versions

The IR is compiled from every NetBox release in `SERIES` (`GNUmakefile`;
4.6 and 4.7 today) into one union. Each model and field carries `since` and
`until`; a choice value that exists in some releases carries `values_in`; a
field's required-ness, writability and clearing semantics can differ per
version (`required_in`, `writable_in`, `clear_by_version`).

At task time the module reads `/api/status/` once, parses the version
(`4.7.5`, `4.7.5-Docker-3.5.0`, `v4.7.5` all work; #1381), and:

- refuses a model or field the version does not have, naming the version that
  introduces it;
- refuses a choice value the version does not have;
- warns, and carries on against the nearest known series, when the version is
  outside the union altogether.

A field is never silently dropped. 3.x sent whatever it was given and NetBox
discarded unknown keys, so a playbook could believe it had set something.

### Testing across versions

Integration fixtures are recorded once, on the newest release, and the
generated targets run on the oldest release covered and the newest of each
series (`tooling/versions.py --matrix`; 4.6.0, 4.6.10 and 4.7.6 today).
`generate.py` works out the oldest release each fixture can run on
from the `since` of the models and fields it touches, and wraps the target in
a block skipped below that version, with the reason in the task name. Where
an older release fails for a reason the data model cannot show (NetBox 4.6.0
answers 500 to a table config without `ordering`, and to a choice set with
`base_choices` and an empty `extra_choices`), `fixture_needs` in
`schema/operations.yaml` says so, and the target is skipped there too.

## Collection versions

Semantic versioning, as the certification programme requires:

- A new NetBox release in a series already covered (the next 4.7 patch) is
  onboarded and ships as a minor: the collection covers a release it did not
  cover before, with whatever fields and choices that release added.
- A new series (4.8) is added to `SERIES` and ships as a minor. Modules and
  fields the series adds appear; nothing is removed.
- Dropping a series from `SERIES`, or a type change to an option, is a major.
  A module for a model NetBox removed becomes a tombstone in
  `meta/runtime.yml` for one major before it goes.

## ansible-core versions

`meta/runtime.yml` requires ansible-core 2.16 or later, the oldest version
Red Hat's Automation Hub import accepts. CI runs sanity and unit tests on
2.16, 2.18, 2.20 and 2.22. The code uses nothing newer than 2.16: `open_url` with
`use_netrc`, `_load_params`, `Constructable`, `Cacheable`.

## Python versions

Modules run on the control node (`connection: local`), so the Python is
Ansible's own: 3.9 or later for the modules (`tests/config.yml`), whatever
ansible-core needs for the plugins.
