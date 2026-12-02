# Onboarding a NetBox release

What happens between a NetBox release and the collection release that covers
it. Every step below is a command; the judgement is in reviewing two diffs.
Rehearsed on 4.7.5 (a patch release) with the IR compiled without it and
then with it: the whole procedure, fixtures and integration run included,
is under an hour of machine time and a few minutes of a person's.

## 1. The data model

NetBox Labs extracts a data model from each NetBox release
(`netbox_data_models/<version>/<version>.yaml`). The data models are not in
this repository, so a maintainer onboards a release: point
`NETBOX_DATA_MODELS` in `local.mk` at a directory that has the new one. The
same team maintains the data models and this collection, so this happens on
the day of the release.

## 2. Compile, diff, regenerate

```bash
make onboard            # a patch release: the series is already in SERIES
make onboard SERIES=4.6,4.7,4.8   # a new minor series; then put it in GNUmakefile too
```

`make onboard` compiles the IR twice from the data models: for the releases
the committed registry lists, which is what the collection covered until
now (`build/ir-previous.json`), and for every release in the series
(`build/ir.json`). Neither is committed. It compares the two, writes a
changelog fragment for the releases added
(`changelogs/fragments/netbox-<version>.yml`) and regenerates the modules,
the registry, `meta/runtime.yml`, the integration targets and
`docs/netbox-versions.md`.

`make ir` stops, rather than guessing, when the release brings:

- a field type the runtime does not know (teach `compile_ir.py` the type);
- a field whose name suggests a secret that is marked nowhere (classify it
  under `secrets` or `not_secrets` in `schema/operations.yaml`);
- a model with no natural key and no declared identity (declare one under
  `identity`, with the reason);
- a reference to a model or field in `schema/operations.yaml` that the union
  no longer has (only in a major release that drops a series).

Read two things:

- The fragment. It is what the release notes will say: object types and
  fields added, choices added, rules changed. If a line surprises you, the
  data model is where to look.
- `git diff --stat plugins/modules`. A patch release changes a handful of
  modules; a minor release changes most of them (every module's
  documentation names the range of releases covered).

## 3. Fixtures and integration

```bash
make netbox-up NETBOX_VERSION=<version>   # the new release, on port 8071
make fixtures                             # re-record against it
make generate                             # the targets and module examples, from the new fixtures
make integration                          # every target against it
```

Re-recording renames every test object, because the factory numbers them,
so every fixture, target and module example changes. What matters in the
diff is a fixture that gained or lost a step or an `update`.

Fixtures are recorded on the newest release and the targets they generate
run on every release CI tests (`tooling/versions.py --matrix`: the oldest
release and the newest of each series). A target that sets a field the
older release lacks is skipped there automatically, with the reason in the
task name; where an older release fails for a reason the data model cannot
show, add it to `fixture_needs` in `schema/operations.yaml` with the reason.

Then the usual checks: `make test`, `make sanity`, `make lint`.

## 4. Release

A NetBox patch or minor release is a collection minor release
(`design/version-compatibility.md`): bump `version` in `galaxy.yml`, run
`antsibull-changelog release`, tag. Before tagging, run
`tooling/generate.py --check`: CI has no data models, so it cannot check
that the generated files match the generator. The release workflow builds,
publishes to Galaxy and Automation Hub, and attaches the tarball to the
GitHub release. A pre-release tag (`v4.1.0-rc.1`) is published to Galaxy
only.

## What a release can change, and what it costs

| The release... | Work |
| --- | --- |
| adds fields or choices (most patch releases) | none beyond the commands above; the fragment lists them |
| adds object types (a minor release) | none; a module, lookup term and integration target are generated for each |
| renames a field | the old name stays available until the release that had it leaves the union; nothing to do now, a `legacy` entry if 3.x users knew it |
| removes a field or object type | nothing until the collection drops the last release that had it (a major) |
| changes what identifies an object | `identity` in `schema/operations.yaml` if the data model's natural key is not what a playbook would say |
| adds an endpoint that allocates (`available-*`) | an `allocators` entry |
| answers 500 to something the data model says is valid | a `fixture_needs` entry with the reason, and a NetBox issue |

## Rehearsal record

4.7.5 onboarded from an IR compiled on 4.6.0–4.7.4 (`tooling/release_notes.py`):

```
NetBox releases added: 4.7.5
  4.7.5: 4 change(s) to the API
    netbox_asn_range - `asn_count` added.
    netbox_cable - `profile` takes `trunk-3c12p`.
    netbox_cable - `profile` takes `trunk-3c8p`.
    netbox_cable - `profile` takes `trunk-4c12p`.
```

Compiling the IR takes 17 seconds; generating, 2; recording all fixtures,
about 10 minutes against a local NetBox; the full integration run, 30 to 60
minutes depending on the machine.
