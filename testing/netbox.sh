#!/usr/bin/env bash
# Start or stop a disposable NetBox for the integration tests.
#
#   testing/netbox.sh up [VERSION]     default: the newest release the collection covers
#   testing/netbox.sh down
#
# `up` writes testing/.env with NETBOX_URL and NETBOX_TOKEN, which
# the integration tests and tooling/fixtures.py read. Everything it creates is under testing/ and is
# gitignored.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
COMMAND="${1:-up}"
NETBOX_PORT="${NETBOX_PORT:-8071}"
NB_DOCKER="$HERE/.netbox-docker${NETBOX_PROJECT:+-$NETBOX_PROJECT}"
ENV_FILE="${NETBOX_ENV_FILE:-$HERE/.env}"

# A fixed project name keeps this stack apart from any other NetBox on the
# machine, such as one started under netbox-docker's default name. Set
# NETBOX_PROJECT (and NETBOX_PORT, NETBOX_ENV_FILE) to run two versions at once.
PROJECT="${NETBOX_PROJECT:-nbansible-acc}"

compose() { (cd "$NB_DOCKER" && docker compose -p "$PROJECT" "$@"); }

if [[ "$COMMAND" == "down" ]]; then
  if [[ -d "$NB_DOCKER" ]]; then
    compose down --volumes --remove-orphans
  fi
  rm -f "$ENV_FILE"
  exit 0
fi

if [[ "$COMMAND" != "up" ]]; then
  echo "usage: $0 up [VERSION] | down" >&2
  exit 2
fi

NETBOX_VERSION="${2:-${NETBOX_VERSION:-$(python3 "$HERE/../tooling/versions.py" --newest)}}"

# The image and the compose files have to come from the same netbox-docker
# release; see resolve_netbox_docker.py for what breaks otherwise.
eval "$(python3 "$HERE/resolve_netbox_docker.py" "$NETBOX_VERSION")"
echo "--- NetBox ${NETBOX_VERSION}: image ${NETBOX_IMAGE_TAG}, netbox-docker ${NETBOX_DOCKER_REF} ---"

current=""
if [[ -d "$NB_DOCKER/.git" ]]; then
  current="$(git -C "$NB_DOCKER" describe --tags --exact-match 2>/dev/null || true)"
fi
if [[ "$current" != "$NETBOX_DOCKER_REF" ]]; then
  if [[ -d "$NB_DOCKER" ]]; then
    compose down --volumes 2>/dev/null || true
    rm -rf "$NB_DOCKER"
  fi
  git clone --quiet --depth 1 --branch "$NETBOX_DOCKER_REF" \
    https://github.com/netbox-community/netbox-docker.git "$NB_DOCKER"
fi

cat > "$NB_DOCKER/docker-compose.override.yml" <<EOF
services:
  netbox:
    image: netboxcommunity/netbox:${NETBOX_IMAGE_TAG}
    ports:
      - "127.0.0.1:${NETBOX_PORT}:8080"
    environment:
      SKIP_SUPERUSER: "false"
      SUPERUSER_NAME: "admin"
      SUPERUSER_PASSWORD: "admin"
    healthcheck:
      test: curl -f http://127.0.0.1:8080/login/ || exit 1
      start_period: 600s
      timeout: 5s
      interval: 15s
  netbox-worker:
    image: netboxcommunity/netbox:${NETBOX_IMAGE_TAG}
EOF

if ! compose up -d --quiet-pull; then
  compose logs --no-color --tail 200 netbox || true
  echo "error: NetBox ${NETBOX_VERSION} failed to start" >&2
  exit 1
fi

echo "--- Waiting for NetBox ---"
for _ in $(seq 1 120); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${NETBOX_PORT}/login/" || echo 000)"
  [[ "$code" == "200" ]] && break
  sleep 5
done
if [[ "$code" != "200" ]]; then
  compose logs --no-color --tail 200 netbox || true
  echo "error: NetBox ${NETBOX_VERSION} did not become healthy" >&2
  exit 1
fi

# netbox-docker's SUPERUSER_API_TOKEN does not produce a usable token from 4.5
# onwards, so mint one inside the container instead.
token="$(compose exec -T netbox /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell -c "
from users.models import Token, User
from users.choices import TokenVersionChoices
user = User.objects.get(username='admin')
Token.objects.filter(user=user).delete()
token = Token(user=user, version=TokenVersionChoices.V1)
token.save()
print(token.plaintext, end='')
" 2>/dev/null | tail -1)"

status="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Token ${token}" \
  "http://127.0.0.1:${NETBOX_PORT}/api/status/")"
if [[ "$status" != "200" ]]; then
  echo "error: the minted token was refused (HTTP ${status})" >&2
  exit 1
fi

cat > "$ENV_FILE" <<EOF
NETBOX_URL=http://127.0.0.1:${NETBOX_PORT}
NETBOX_TOKEN=${token}
NETBOX_VERSION=${NETBOX_VERSION}
EOF
echo "--- NetBox ${NETBOX_VERSION} ready at http://127.0.0.1:${NETBOX_PORT}; credentials in testing/.env ---"
