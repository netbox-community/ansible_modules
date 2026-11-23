# Red Hat certification

What Red Hat's partner certification for Automation Hub requires, from
`ansible-collections/partner-certification-requirements` and from the review
of netbox.netbox 3.23, and where this repository meets each point.

| Requirement | Where |
| --- | --- |
| `requires_ansible` lower bound of at least 2.16 | `meta/runtime.yml` (generated: `>=2.16.0`) |
| `ansible-test sanity` clean on the supported ansible-core versions | `make sanity`; CI `sanity` job on stable-2.16, 2.18, 2.20 and 2.22 |
| `ansible-lint --profile production` clean; no `no-handler` in `skip_list`; `no-log-password` in `warn_list` | `.ansible-lint`; CI `lint` job |
| No Python dependencies beyond ansible-core, or dependencies declared and available | none; `requirements.txt` says so |
| Collection dependencies declared in `galaxy.yml` | none |
| README per the certified template: description, requirements, installation from Automation Hub first, use cases, testing, support statement, changelog link, license | `README.md` |
| All README links absolute | `README.md` |
| Changelog maintained with antsibull-changelog, linked from the README | `changelogs/`, `CHANGELOG.rst` |
| Version consistent across `galaxy.yml`, the changelog and the tag | release workflow checks before publishing |
| OSI license, visible in `galaxy.yml` and the README | GPL-3.0-or-later; `LICENSE` |
| Modules document every option, with `no_log` settled on anything secret-looking | generated from the IR; secrets from the data model plus `schema/operations.yaml` |
| Publication to Automation Hub alongside Galaxy | `.github/workflows/release.yml` |
| The partner-certification-checker workflow | `.github/workflows/certification.yml` (pinned to v6.0.0) |

## Things the review of 3.x raised

- *Blocking*: `requires_ansible >=2.16.0`. Fixed upstream in 3.24.0; generated here.
- `no-handler` in the lint skip list: not skipped here.
- `no-log-password` in `warn_list`: present.
- README: support statement, installation from Automation Hub, version
  consistency, changelog links: see `README.md`.
- `pyproject.toml` version: there is no `pyproject.toml`; the version lives in
  `galaxy.yml` only.
- Run `ansible-test sanity` on core 2.16 with Python 3.12: `make sanity` does
  (`--python 3.12`).

## What certification does not cover, and we test anyway

Integration against real NetBox versions (`make integration`, CI
`integration` job), and unit tests of every module and plugin against the
fake NetBox.
