#!/usr/bin/env python3
"""
Pair a NetBox version with the netbox-docker release that built its image.

The plain image tags (netboxcommunity/netbox:v4.5.0) do not identify a build:
each is produced by whichever netbox-docker release was current when that NetBox
version shipped. Running one against a different netbox-docker checkout is
unsupported and fails in obscure ways -- v4.5.0 was built by netbox-docker 3.4.2,
which predates the 'netbox' system user that 4.0.0 onwards declare in
docker-compose.yml.

netbox-docker also publishes paired tags of the form v<netbox>-<netbox_docker>,
which do identify a build. This resolves a NetBox version to that pair so the
image and the compose files always come from the same netbox-docker release.

Usage:
    eval "$(python3 resolve_netbox_docker.py 4.5.0)"
    # NETBOX_IMAGE_TAG=v4.5.0-3.4.2
    # NETBOX_DOCKER_REF=3.4.2
"""

import argparse
import json
import re
import subprocess
import sys

REGISTRY = 'https://registry-1.docker.io/v2/netboxcommunity/netbox'
AUTH_URL = ('https://auth.docker.io/token'
            '?service=registry.docker.io&scope=repository:netboxcommunity/netbox:pull')

# Nothing below this is in scope. Earlier pairings are also unusable in practice:
# v4.5.0 pairs only with netbox-docker 3.4.2, whose superuser-token startup
# script writes into a column NetBox 4.5 had shortened, so the container dies
# during boot with 'value too long for type character varying(12)'.
MINIMUM_SUPPORTED = '4.6.0'


def require_exact_version(netbox_version):
    """
    Insist on an exact X.Y.Z release.

    A minor-level version such as '4.5' would otherwise match the rolling
    v4.5-<netbox_docker> tag, which follows the latest patch release and so
    cannot pin an extraction to a known NetBox.
    """
    if not re.fullmatch(r'\d+\.\d+\.\d+', netbox_version):
        raise ValueError(
            f"NetBox version must be an exact X.Y.Z release, got '{netbox_version}'."
        )


def check_supported(netbox_version, minimum=MINIMUM_SUPPORTED):
    """Reject versions below the supported floor before any Docker work starts."""
    require_exact_version(netbox_version)
    if parse_version(netbox_version) < parse_version(minimum):
        raise ValueError(
            f'NetBox {netbox_version} is below the supported floor of {minimum}.'
        )


def parse_version(text):
    """'4.10.2' -> (4, 10, 2), for ordering that is not lexicographic."""
    return tuple(int(part) for part in text.split('.'))


def select_pairing(tags, netbox_version):
    """
    Find the newest netbox-docker release that published an image for this
    NetBox version.

    Returns (image_tag, netbox_docker_ref). Raises LookupError when the version
    has no paired tag, which means it cannot be built reproducibly.
    """
    require_exact_version(netbox_version)
    pattern = re.compile(rf'^v{re.escape(netbox_version)}-(\d+\.\d+\.\d+)$')

    candidates = []
    for tag in tags:
        match = pattern.match(tag)
        if match:
            candidates.append((parse_version(match.group(1)), tag, match.group(1)))

    if not candidates:
        raise LookupError(
            f'No netboxcommunity/netbox tag of the form v{netbox_version}-<netbox-docker> '
            f'exists, so this version cannot be built against a matching netbox-docker '
            f'release.'
        )

    _, image_tag, docker_ref = max(candidates)
    return image_tag, docker_ref


def _curl(url, *args):
    """Fetch JSON with curl, which uses the system trust store and so behaves
    the same here as in the rest of the prototype tooling."""
    result = subprocess.run(
        ['curl', '-sSf', '-m', '30', *args, url],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f'curl exited {result.returncode}')
    return json.loads(result.stdout)


def fetch_tags():
    """List every published tag for the netboxcommunity/netbox image."""
    token = _curl(AUTH_URL)['token']
    return _curl(f'{REGISTRY}/tags/list', '-H', f'Authorization: Bearer {token}')['tags']


def main():
    parser = argparse.ArgumentParser(
        description='Pair a NetBox version with the netbox-docker release that built it'
    )
    parser.add_argument('netbox_version', help='Exact NetBox release, X.Y.Z')
    parser.add_argument(
        '--enforce-floor',
        action='store_true',
        help=f'Reject versions below {MINIMUM_SUPPORTED}. Used when extracting a '
             f'committed baseline; the development harness may still stand up '
             f'older versions.',
    )
    args = parser.parse_args()
    netbox_version = args.netbox_version

    try:
        if args.enforce_floor:
            check_supported(netbox_version)
        image_tag, docker_ref = select_pairing(fetch_tags(), netbox_version)
    except (LookupError, ValueError) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 1
    except Exception as e:
        print(f'ERROR: could not query the image registry: {e}', file=sys.stderr)
        return 1

    print(f'NETBOX_IMAGE_TAG={image_tag}')
    print(f'NETBOX_DOCKER_REF={docker_ref}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
