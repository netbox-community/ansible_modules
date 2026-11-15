#!/usr/bin/env python3
"""
Summarises a 3.x compatibility run from the JSON lines compat_record wrote:
how many module tasks ran as 3.x wrote them, how many assertions about the
result still hold, and every failure grouped by task file.

    report.py RESULTS.jsonl [--markdown OUT.md]
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ASSERT_ACTIONS = {"assert", "ansible.builtin.assert"}
SETUP_ACTIONS = {"set_fact", "ansible.builtin.set_fact", "debug", "ansible.builtin.debug", "include_tasks",
                 "ansible.builtin.include_tasks", "pause", "ansible.builtin.pause"}


def load(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def classify(entry):
    if entry["action"] in ASSERT_ACTIONS:
        return "assert"
    if entry["action"] in SETUP_ACTIONS:
        return "setup"
    return "module"


def expected_failures(entries):
    """
    Module tasks the suite expects to fail: a later assertion says
    `<register> is failed`. The assertion itself may still fail on the
    wording of the message, which is counted under assertions.
    """
    expected = set()
    for index, entry in enumerate(entries):
        if entry["status"] != "failed" or classify(entry) != "module" or not entry.get("register"):
            continue
        wanted = ("%s is failed" % entry["register"], "%s.failed" % entry["register"], "%s['failed']" % entry["register"])
        for later in entries[index + 1:index + 4]:
            that = later.get("that") or []
            if any(w in str(t) for t in (that if isinstance(that, list) else [that]) for w in wanted):
                expected.add(index)
                break
    return expected


def summarise(entries):
    by_file = defaultdict(lambda: {"module": [0, 0], "assert": [0, 0], "setup": [0, 0], "failures": [], "expected": 0})
    expected = expected_failures(entries)
    for index, entry in enumerate(entries):
        if entry["status"] == "skipped":
            continue
        kind = classify(entry)
        bucket = by_file[entry["file"] or "?"]
        if index in expected:
            bucket["expected"] += 1
            bucket[kind][0] += 1  # it did what the suite wanted
            continue
        bucket[kind][0 if entry["status"] == "ok" else 1] += 1
        if entry["status"] == "failed":
            bucket["failures"].append(entry)
    return by_file


def render(by_file):
    lines = ["# netbox.netbox 3.x integration suite against this collection", ""]
    totals = {"module": [0, 0], "assert": [0, 0]}
    for bucket in by_file.values():
        for kind in totals:
            totals[kind][0] += bucket[kind][0]
            totals[kind][1] += bucket[kind][1]
    for kind, label in (("module", "Module tasks (3.x inputs accepted)"), ("assert", "Assertions (3.x outputs preserved)")):
        ok, failed = totals[kind]
        total = ok + failed
        pct = (100.0 * ok / total) if total else 0
        lines.append(f"- {label}: {ok}/{total} ({pct:.1f}%)")
    expected = sum(b["expected"] for b in by_file.values())
    if expected:
        lines.append(f"- Module tasks the suite expects to fail, and that did: {expected} (counted as ok)")
    lines.append("")
    lines.append("| File | Module tasks ok/failed | Assertions ok/failed |")
    lines.append("| --- | --- | --- |")
    for name in sorted(by_file):
        b = by_file[name]
        lines.append(f"| {name} | {b['module'][0]}/{b['module'][1]} | {b['assert'][0]}/{b['assert'][1]} |")
    lines.append("")
    lines.append("## Failures")
    for name in sorted(by_file):
        failures = by_file[name]["failures"]
        if not failures:
            continue
        lines.append("")
        lines.append(f"### {name}")
        for f in failures:
            kind = classify(f)
            detail = f.get("assertion") if kind == "assert" else (f.get("msg") or f.get("module_stderr") or f.get("exception") or "")
            detail = str(detail).replace("\n", " ")[:400]
            lines.append(f"- [{kind}] {f['name']}: `{detail}`")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("results", type=Path)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args(argv)
    by_file = summarise(load(args.results))
    text = render(by_file)
    if args.markdown:
        args.markdown.write_text(text)
    print("\n".join(text.splitlines()[:5]))


if __name__ == "__main__":
    main()
