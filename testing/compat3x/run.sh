#!/usr/bin/env bash
#
# Runs the previous collection's (netbox.netbox 3.x) integration suite against
# this collection, so a 3.x playbook's inputs and outputs are checked against
# NetBox rather than against the migration guide.
#
#   testing/compat3x/run.sh [modules|inventory|all]
#
# Needs: a NetBox described by $NETBOX_ENV (testing/.env.compat by default;
# `make netbox-up NETBOX_STACK=compat NETBOX_PORT=8073` makes one), and a
# checkout of netbox-community/ansible_modules at $ANSIBLE_MODULES_3X (cloned
# at $COMPAT_3X_REF when unset). The suite seeds NetBox itself with its
# netbox-deploy.py, which needs pynetbox: a venv for that is made under build/.
#
# Writes build/compat/report.md and build/compat/results.jsonl.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WHAT="${1:-all}"
NETBOX_ENV="${NETBOX_ENV:-$ROOT/testing/.env.compat}"
SUITE_VERSION="${COMPAT_SUITE_VERSION:-v4.5}"
COMPAT_3X_REF="${COMPAT_3X_REF:-v3.24.0}"
ANSIBLE_MODULES_3X="${ANSIBLE_MODULES_3X:-$ROOT/build/ansible_modules-3.x}"
OUT="$ROOT/build/compat"
VENV="$ROOT/.venv"
TOOLS_VENV="$ROOT/build/venv-compat"

# shellcheck disable=SC1090
set -a; . "$NETBOX_ENV"; set +a

if [[ ! -d "$ANSIBLE_MODULES_3X" ]]; then
  git clone --quiet --depth 1 --branch "$COMPAT_3X_REF" \
    https://github.com/netbox-community/ansible_modules.git "$ANSIBLE_MODULES_3X"
fi
if [[ ! -x "$TOOLS_VENV/bin/python" ]]; then
  "$VENV/bin/python" -m venv "$TOOLS_VENV"
  "$TOOLS_VENV/bin/pip" install --quiet pynetbox packaging deepdiff
fi

# The suite's lookup tests use community.general's json_query, which needs jmespath.
if ! "$VENV/bin/python" -c 'import jmespath' 2>/dev/null; then
  if command -v uv >/dev/null; then uv pip install --python "$VENV/bin/python" --quiet jmespath
  else "$VENV/bin/python" -m pip install --quiet jmespath; fi
fi
mkdir -p "$OUT/collections"
if [[ ! -d "$OUT/collections/ansible_collections/community/general" ]]; then
  "$VENV/bin/ansible-galaxy" collection install community.general -p "$OUT/collections"
fi

echo "--- preparing the $SUITE_VERSION suite from $ANSIBLE_MODULES_3X ---"
"$VENV/bin/python" "$HERE/prepare.py" "$ANSIBLE_MODULES_3X" "$OUT/suite" --netbox-url "$NETBOX_URL" --version "$SUITE_VERSION"

# The suite's seed script is not resumable and the suite assumes the IDs a
# fresh database gives, so the NetBox must be empty (COMPAT_SKIP_SEED=1 reuses
# one this script seeded before, for the inventory part alone).
if [[ -z "${COMPAT_SKIP_SEED:-}" ]]; then
sites="$(curl -s -m 120 -H "Authorization: Token $NETBOX_TOKEN" "$NETBOX_URL/api/dcim/sites/?limit=1" | "$VENV/bin/python" -c 'import json,sys; print(json.load(sys.stdin)["count"])')"
if [[ "$sites" != "0" ]]; then
  echo "error: $NETBOX_URL already has $sites site(s); the 3.x suite needs a fresh NetBox" >&2
  echo "       make netbox-down NETBOX_STACK=compat NETBOX_PORT=8073 && make netbox-up NETBOX_STACK=compat NETBOX_PORT=8073" >&2
  exit 2
fi
echo "--- seeding NetBox with the suite's own data (netbox-deploy.py) ---"
NETBOX_HOST="$NETBOX_URL" NETBOX_TOKEN="$NETBOX_TOKEN" "$TOOLS_VENV/bin/python" "$ANSIBLE_MODULES_3X/tests/integration/netbox-deploy.py"
fi

# A copy of the collection, so edits to the working tree during a long run do not change what runs.
SNAPSHOT="$OUT/snapshot/ansible_collections/netbox/netbox"
mkdir -p "$SNAPSHOT"
rsync -a --delete --exclude-from="$ROOT/.sanity-exclude" "$ROOT/" "$SNAPSHOT/"
cd "$SNAPSHOT"
export ANSIBLE_COLLECTIONS_PATH="$OUT/snapshot:$OUT/collections"
export ANSIBLE_CALLBACK_PLUGINS="$HERE/callback_plugins"
export ANSIBLE_CALLBACKS_ENABLED=compat_record
export ANSIBLE_TRANSFORM_INVALID_GROUP_CHARS=always
export ANSIBLE_INVENTORY_ENABLED=netbox.netbox.nb_inventory,auto,host_list,yaml,ini
export COMPAT_RECORD="$OUT/results.jsonl"
# macOS: Ansible forks workers after Python has touched the Objective-C runtime; without this the fork aborts.
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NETBOX_TIMEOUT="${NETBOX_TIMEOUT:-300}"
rm -f "$COMPAT_RECORD"

if [[ "$WHAT" == "modules" || "$WHAT" == "all" ]]; then
  echo "--- running the module tasks ---"
  # COMPAT_ARGS may hold several arguments, so it is left unquoted to be split into them.
  # shellcheck disable=SC2086
  "$VENV/bin/ansible-playbook" -i localhost, "$OUT/suite/run.yml" ${COMPAT_ARGS:-} > "$OUT/modules.log" 2>&1 || true
  "$VENV/bin/python" "$HERE/report.py" "$COMPAT_RECORD" --markdown "$OUT/report.md"
fi

if [[ "$WHAT" == "inventory" || "$WHAT" == "all" ]]; then
  echo "--- running the inventory configurations ---"
  rm -rf /tmp/inventory_netbox
  status=0
  for inventory in "$OUT"/suite/inventories/*.yml; do
    name="$(basename "${inventory%.yml}")"
    "$VENV/bin/ansible-inventory" --list --inventory "$inventory" --output "$OUT/suite/inventories/$name.out.json" > "$OUT/inventory-$name.log" 2>&1 || true
    if "$TOOLS_VENV/bin/python" "$OUT/suite/compare_inventory_json.py" --netbox-version "$SUITE_VERSION" \
        "$OUT/suite/inventories/$name.json" "$OUT/suite/inventories/$name.out.json" > "$OUT/inventory-$name.diff" 2>&1; then
      echo "ok   $name"
    else
      echo "DIFF $name (build/compat/inventory-$name.diff)"
      status=1
    fi
  done
  [[ "$status" == 0 ]] && echo "inventory output matches 3.x for every configuration"
fi
echo "--- report: build/compat/report.md ---"
