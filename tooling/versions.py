#!/usr/bin/env python3
"""
The NetBox releases the collection covers, for scripts and CI, so nothing
else has to repeat the list:

    versions.py --all       every release, oldest first
    versions.py --oldest    the oldest release supported
    versions.py --newest    the newest release covered
    versions.py --matrix    a GitHub Actions matrix as JSON: the oldest release,
                            and the newest of each minor series

The list is read from the committed registry, which generate.py writes from
the IR. The IR itself is a build product, so CI does not have it.
"""
import argparse
import json
import runpy
import sys
from pathlib import Path

REGISTRY_PATH = Path(__file__).resolve().parent.parent / 'plugins' / 'module_utils' / 'netbox_registry.py'


def versions(registry_path=REGISTRY_PATH):
    return runpy.run_path(str(registry_path))['REGISTRY']['netbox_versions']


def matrix(all_versions):
    """The releases integration runs against: the oldest, and the newest of each minor series."""
    newest_per_series = {}
    for version in all_versions:
        newest_per_series['.'.join(version.split('.')[:2])] = version
    chosen = [all_versions[0]] + [v for v in newest_per_series.values() if v != all_versions[0]]
    return {'netbox': chosen}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--all', action='store_true')
    group.add_argument('--oldest', action='store_true')
    group.add_argument('--newest', action='store_true')
    group.add_argument('--matrix', action='store_true')
    args = parser.parse_args(argv)
    all_versions = versions()
    if args.all:
        print('\n'.join(all_versions))
    elif args.oldest:
        print(all_versions[0])
    elif args.newest:
        print(all_versions[-1])
    else:
        print(json.dumps(matrix(all_versions)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
