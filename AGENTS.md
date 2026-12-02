# AGENTS.md

Guidance for anyone changing this repository, coding agents included. The
design documents in `design/` give the reasoning; this file lists the rules
that are easy to break without noticing.

## How the collection is built

There is no hand-written code per NetBox model. `tooling/compile_ir.py`
compiles the data models NetBox Labs keeps of each NetBox release into an
intermediate representation, `build/ir.json`. Neither the data models nor the
IR are in this repository. `tooling/generate.py` renders the IR into one
module file per model, the registry in
`plugins/module_utils/netbox_registry.py`, and `meta/runtime.yml`. A module
file is documentation, an argument spec, and the model's IR entry handed to
the one generic runtime in `plugins/module_utils/netbox_runtime.py`. The
inventory and lookup plugins read the same registry. Fix a behaviour in the
runtime, the plugins, or the IR; never with a special case for one model in a
generated file.

## Rules

- **Generated files are not edited.** `plugins/modules/*.py`,
  `plugins/module_utils/netbox_registry.py`, `meta/runtime.yml` and
  `tests/integration/targets/netbox_*/` come from `make generate`. Change the
  IR, `schema/operations.yaml`, or the generator, and commit what
  `make generate` changes with it. CI has no data models, so it cannot check
  that the generated files are current: `tooling/generate.py --check` does,
  and is run before a release.
- **Option names follow NetBox's API.** A `data` key is the API's field name,
  a module is `netbox_` plus the endpoint's singular name, a lookup term is
  the endpoint name. One rule in `compile_ir.py` (`assign_type_names`) names
  them all. Names the 3.x collection used differently become redirects in
  `schema/operations.yaml` (`module_aliases`), never a second module.
- **Identity comes from the data model.** A model's natural key is its
  identity. Where the data model has none, `schema/operations.yaml` declares
  one under `identity`, with a comment saying why those fields. Do not make
  the runtime guess.
- **Secrets come from the data model** (`sensitive`, `sensitive_keys`).
  `schema/operations.yaml` adds the collection's own under `secrets`, and the
  look-alikes that hold none under `not_secrets`. `make ir` stops when a field
  whose name suggests a secret is marked nowhere. Classify it; do not loosen
  the check.
- **One union across NetBox series** (`design/version-compatibility.md`): the
  IR covers every version in `SERIES`, with per-field `since`/`until`. A field
  the connected NetBox lacks is refused with the version it needs, not dropped.
  A new NetBox version ships as a minor release; a module or field is only
  removed in a major.
- **No Python dependencies.** The collection uses
  `ansible.module_utils.urls`; `requirements.txt` stays empty of packages.
  Certification depends on it (`design/certification.md`).
- **Tests run against a fake and against NetBox.** Unit tests use
  `tests/unit/fake_netbox.py`, which answers like NetBox from the registry;
  when the fake has to learn new behaviour to pass a test, check the real
  API does the same. Integration targets are generated from fixtures the
  fixture factory records (`make fixtures`); the only hand-written fixtures
  are in `tests/integration/fixtures/handwritten/`, for what the factory
  cannot record (a file upload), and they say why at the top.
- **3.x compatibility is declared and measured.** A name or shape the
  previous collection accepted goes in `schema/operations.yaml` under
  `legacy` (or `legacy_options`, `lookup_term_aliases`), never as a special
  case in the runtime for one module. `testing/compat3x/run.sh` runs the 3.x
  collection's own integration suite against this one; its report is the
  compatibility claim (`docs/compatibility-with-3.x.md`). Anything it
  catches is fixed in the declarations or the runtime, not in the suite.
- **A NetBox release is onboarded with `make onboard`**
  (`docs/onboarding-a-netbox-release.md`); the changelog fragment it writes
  and `docs/netbox-versions.md` are generated from the IR, not written.
- **The repository is public.** Do not link to private repositories or
  documents. Do not commit tokens; `testing/.env` and `local.mk` stay
  untracked. Make no claims of certification in repository files until Red
  Hat has certified a release.

## Commands

```bash
make ir                      # recompile the IR; needs NETBOX_DATA_MODELS (local.mk)
make generate                # modules, registry, meta/runtime.yml, integration targets
make test                    # unit tests (pytest) against the fake NetBox
make sanity                  # ansible-test sanity, as certification runs it
make lint                    # ansible-lint, production profile
make netbox-up               # the newest NetBox release covered, on port 8071 (NETBOX_VERSION, NETBOX_PORT)
make fixtures                # record integration fixtures from the factory
make integration             # every integration target against that NetBox
make integration ARGS="-e targets=netbox_site,netbox_device"
make netbox-up NETBOX_STACK=46 NETBOX_VERSION=4.6.0 NETBOX_PORT=8072   # a second NetBox beside the first
make integration NETBOX_STACK=46
make build-collection        # the tarball Galaxy and Automation Hub take
make netbox-down
make onboard                 # a new NetBox release: recompile, changelog fragment, regenerate (docs/onboarding-a-netbox-release.md)
make netbox-up NETBOX_STACK=compat NETBOX_PORT=8073 && testing/compat3x/run.sh   # the 3.x suite against this collection
```

`local.mk` (untracked) holds `NETBOX_DATA_MODELS` and `NETBOX_FIXTURE_FACTORY`,
the paths to the data models and to the fixture factory that records
integration fixtures. NetBox Labs maintains both outside this repository.
`make ir`, `make generate`, `make onboard` and `make fixtures` need them;
every other command runs from a clone.

Prose in this repository is plain and direct: full sentences, no marketing,
and comments only for constraints the code cannot show.
