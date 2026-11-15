#!/usr/bin/env python3
"""
Prepares the previous collection's (netbox.netbox 3.x) integration suite to
run against this collection: copies the module task files, points them at
the NetBox under test, and makes every task continue on failure so one
failed assertion does not hide the tasks after it.

    prepare.py SUITE_DIR OUT_DIR --netbox-url URL

SUITE_DIR is a checkout of netbox-community/ansible_modules;
OUT_DIR receives tasks/, inventories/ and run.yml.
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

import yaml

OLD_URL = "http://localhost:32768"
TOKEN_EXPRESSION = re.compile(
    r"""\{\{ lookup\('file', '/tmp/\.netbox_test_token', errors='ignore'\) \| default\(lookup\('env', 'NETBOX_TOKEN', default='[0-9a-f]+'\), true\) \}\}"""
)
NEW_TOKEN = "{{ lookup('env', 'NETBOX_TOKEN') }}"


class Unsafe(str):
    """An `!unsafe` scalar, kept as Ansible wrote it."""


class Loader(yaml.SafeLoader):
    pass


class Dumper(yaml.SafeDumper):
    pass


Loader.add_constructor("!unsafe", lambda loader, node: Unsafe(loader.construct_scalar(node)))
Dumper.add_representer(Unsafe, lambda dumper, data: dumper.represent_scalar("!unsafe", str(data)))


def rewrite(text, netbox_url):
    text = text.replace(OLD_URL, netbox_url)
    text = TOKEN_EXPRESSION.sub(NEW_TOKEN, text)
    text = text.replace("default='0123456789abcdef0123456789abcdef01234567'", "default=''")
    return text


def task_files(suite_tasks):
    """The task files in the order main.yml includes them."""
    main = yaml.load((suite_tasks / "main.yml").read_text(), Loader=Loader)
    files = []
    for task in main:
        include = task.get("ansible.builtin.include_tasks") or task.get("include_tasks") or {}
        name = include.get("file") if isinstance(include, dict) else include
        if name:
            files.append(name)
    return files


def continue_on_failure(tasks):
    """Every task carries ignore_errors, so a failure is recorded and the run goes on."""
    out = []
    for task in tasks:
        if not isinstance(task, dict):
            out.append(task)
            continue
        if "block" in task:
            task["block"] = continue_on_failure(task["block"])
            for key in ("rescue", "always"):
                if key in task:
                    task[key] = continue_on_failure(task[key])
        else:
            task["ignore_errors"] = True
        out.append(task)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("suite_dir", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--netbox-url", required=True)
    parser.add_argument("--version", default="v4.5", help="the suite's NetBox version folder, such as v4.5")
    args = parser.parse_args(argv)

    targets = args.suite_dir / "tests" / "integration" / "targets"
    suite_tasks = targets / args.version / "tasks"
    if not suite_tasks.is_dir():
        sys.exit(f"{suite_tasks} is not a directory")
    out_tasks = args.out_dir / "tasks"
    shutil.rmtree(args.out_dir, ignore_errors=True)
    out_tasks.mkdir(parents=True)

    files = task_files(suite_tasks)
    for name in files:
        text = rewrite((suite_tasks / name).read_text(), args.netbox_url)
        tasks = yaml.load(text, Loader=Loader) or []
        (out_tasks / name).write_text(yaml.dump(continue_on_failure(tasks), Dumper=Dumper, sort_keys=False, width=1000))

    # One play that includes each file in the suite's own order, tagging each
    # task with its file so the report can group by module.
    play = [{
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "tasks": [
            {
                "name": f"{name}",
                "ansible.builtin.include_tasks": {"file": f"tasks/{name}", "apply": {"tags": [name[:-4]]}},
                "tags": [name[:-4]],
            }
            for name in files
        ],
    }]
    (args.out_dir / "run.yml").write_text(yaml.safe_dump(play, sort_keys=False))

    inventories = targets / f"inventory-{args.version}" / "files"
    if inventories.is_dir():
        out_inv = args.out_dir / "inventories"
        out_inv.mkdir()
        for path in inventories.glob("*.yml"):
            (out_inv / path.name).write_text(rewrite(path.read_text(), args.netbox_url))
        for path in inventories.glob("*.json"):
            shutil.copy(path, out_inv / path.name)
        shutil.copy(targets / f"inventory-{args.version}" / "compare_inventory_json.py", args.out_dir / "compare_inventory_json.py")

    print(f"{len(files)} task files, inventories: {inventories.is_dir()}")


if __name__ == "__main__":
    main()
