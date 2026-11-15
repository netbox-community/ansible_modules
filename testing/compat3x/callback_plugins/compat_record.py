# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""
Records every task result of the 3.x compatibility run as one JSON line in
COMPAT_RECORD (a file path from the environment), so report.py can tell a
module task that failed (an input the collection does not take) from an
assertion that failed (an output that differs from 3.x).
"""
from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import os

from ansible.plugins.callback import CallbackBase

DOCUMENTATION = """
    name: compat_record
    type: notification
    short_description: records task results as JSON lines
    description:
      - Writes one JSON object per task result to the file named by the COMPAT_RECORD environment variable.
    requirements:
      - set as a callback plugin and enabled with callbacks_enabled
"""


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "notification"
    CALLBACK_NAME = "compat_record"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self):
        super(CallbackModule, self).__init__()
        self.path = os.environ.get("COMPAT_RECORD", "compat-results.jsonl")
        self.handle = open(self.path, "a")

    def _record(self, result, status):
        task = result._task
        body = result._result or {}
        entry = {
            "status": status,
            "name": task.get_name(),
            "action": task.action,
            "tags": list(task.tags),
            "file": (task.get_path() or "").split(":")[0].rsplit("/", 1)[-1],
            "msg": body.get("msg"),
            "assertion": body.get("assertion"),
            "that": task.args.get("that") if task.action in ("assert", "ansible.builtin.assert") else None,
            "register": task.register,
            "changed": body.get("changed"),
        }
        if status == "failed" and task.action not in ("assert", "ansible.builtin.assert"):
            entry["module_stderr"] = (body.get("module_stderr") or "")[-800:]
            entry["exception"] = (body.get("exception") or "")[-800:]
        self.handle.write(json.dumps(entry) + "\n")
        self.handle.flush()

    def v2_runner_on_ok(self, result):
        self._record(result, "ok")

    def v2_runner_on_failed(self, result, ignore_errors=False):
        self._record(result, "failed")

    def v2_runner_on_skipped(self, result):
        self._record(result, "skipped")
