SERIES ?= 4.6,4.7
PYTHON ?= .venv/bin/python
VENV := $(abspath .venv)
PY := $(abspath $(PYTHON))
NETBOX_PORT ?= 8071
# The newest NetBox release the collection covers, from the committed registry.
NETBOX_VERSION ?= $(shell $(PYTHON) tooling/versions.py --newest)
# A second NetBox beside the first: make netbox-up NETBOX_STACK=46 NETBOX_VERSION=4.6.0 NETBOX_PORT=8072
NETBOX_STACK ?=
NETBOX_ENV := testing/.env$(if $(NETBOX_STACK),.$(NETBOX_STACK))
STACK_ENV := NETBOX_PORT=$(NETBOX_PORT) NETBOX_ENV_FILE=$(abspath $(NETBOX_ENV)) $(if $(NETBOX_STACK),NETBOX_PROJECT=nbansible-$(NETBOX_STACK))

# Machine-specific settings, such as NETBOX_DATA_MODELS, kept out of git.
-include local.mk

# ansible-test insists on the collection living under
# ansible_collections/<namespace>/<name>; build/ holds a symlink tree for it.
NAMESPACE := $(shell sed -n 's/^namespace: *//p' galaxy.yml)
NAME := $(shell sed -n 's/^name: *//p' galaxy.yml)
TREE := build/ansible_collections/$(NAMESPACE)/$(NAME)

default: generate

# Recompile the IR from NetBox's data models, read from the directory in
# NETBOX_DATA_MODELS. The IR is a build product (build/ir.json), not committed;
# CI does not run this.
ir:
	$(PYTHON) tooling/compile_ir.py --series $(SERIES) --out build/ir.json

# Onboard the NetBox releases the data models have that the collection does
# not cover yet. The IR is compiled twice: for the releases the committed
# registry lists, which is what the collection covered until now, and for
# every release in SERIES. What differs becomes a changelog fragment, and the
# generated files are regenerated. Then record fixtures against the newest
# release and run the integration targets (docs/onboarding-a-netbox-release.md).
onboard:
	$(PYTHON) tooling/compile_ir.py $$($(PYTHON) tooling/versions.py --all) --out build/ir-previous.json
	$(MAKE) ir
	$(PYTHON) tooling/release_notes.py build/ir-previous.json build/ir.json --fragment-dir changelogs/fragments
	$(MAKE) generate

# Regenerate every generated file from the IR: modules, the registry, the
# runtime metadata, docs and integration test targets.
generate:
	$(PYTHON) tooling/generate.py

# Re-record the integration fixtures against the NetBox from netbox-up.
fixtures:
	NETBOX_DATA_MODELS=$(NETBOX_DATA_MODELS) NETBOX_FIXTURE_FACTORY=$(NETBOX_FIXTURE_FACTORY) $(PYTHON) tooling/fixtures.py $(ARGS)

tree:
	@mkdir -p $(dir $(TREE))
	@[ -L $(TREE) ] || ln -s ../../.. $(TREE)

test: tree
	cd $(TREE) && ANSIBLE_COLLECTIONS_PATH=$(abspath build) PYTHONPATH=$(abspath build) $(PY) -m pytest tests/unit -q $(ARGS)

# ansible-test resolves symlinks and lists files through git, so it gets a
# real copy of the collection outside this repository: just what the built
# artifact would contain.
SANITY_ROOT ?= $(if $(TMPDIR),$(TMPDIR),/tmp)/nb_ansible-sanity
SANITY_TREE := $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME)
sanity-tree:
	@mkdir -p $(SANITY_TREE)
	rsync -a --delete --exclude-from=.sanity-exclude ./ $(SANITY_TREE)/

sanity: sanity-tree
	cd $(SANITY_TREE) && $(VENV)/bin/ansible-test sanity --python 3.12 --local $(ARGS)

lint:
	$(VENV)/bin/ansible-lint --profile production

build-collection:
	mkdir -p build && $(VENV)/bin/ansible-galaxy collection build --force --output-path build

# Integration tests against a real NetBox. `make netbox-up` starts one.
integration: tree
	set -a; . $(NETBOX_ENV); set +a; cd $(TREE) && ANSIBLE_COLLECTIONS_PATH=$(abspath build) ANSIBLE_ROLES_PATH=tests/integration/targets $(VENV)/bin/ansible-playbook -i localhost, tests/integration/run.yml $(ARGS)

netbox-up:
	$(STACK_ENV) testing/netbox.sh up $(NETBOX_VERSION)

netbox-down:
	$(STACK_ENV) testing/netbox.sh down

.PHONY: default ir onboard generate fixtures tree test sanity-tree sanity lint build-collection integration netbox-up netbox-down
