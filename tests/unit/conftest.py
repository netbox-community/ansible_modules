# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import functools
import os
import importlib
import json

import pytest

from ansible.module_utils import basic
from ansible.module_utils.common import warnings as module_warnings
from ansible.utils.display import Display
from ansible.module_utils.common.text.converters import to_bytes
from ansible.plugins.loader import init_plugin_loader

# The plugin loaders need the collection tree this file lives in, as
# ansible-playbook would get it from ANSIBLE_COLLECTIONS_PATH.
init_plugin_loader([os.environ[p] for p in ("ANSIBLE_COLLECTIONS_PATH",) if os.environ.get(p)])

from ansible_collections.netbox.netbox.plugins.module_utils import netbox_client, netbox_runtime
from ansible_collections.netbox.netbox.tests.unit.fake_netbox import FakeNetBox


class ModuleExit(Exception):
    def __init__(self, result):
        super(ModuleExit, self).__init__(result.get("msg"))
        self.result = result


class ModuleFailed(ModuleExit):
    pass


@pytest.fixture
def netbox():
    return FakeNetBox()


@pytest.fixture
def run_module(monkeypatch, netbox):
    """
    Run a generated module the way Ansible would: its main() with the
    task's arguments, against the fake NetBox. Returns the result dict;
    raises ModuleFailed when the module failed.
    """
    monkeypatch.setattr(
        netbox_runtime, "NetBoxClient",
        functools.partial(netbox_client.NetBoxClient, transport=netbox.transport),
    )

    def exit_json(self, **kwargs):
        kwargs.setdefault("changed", False)
        self._return_formatted(kwargs)  # adds the warnings and deprecations the module raised, as Ansible does
        raise ModuleExit(kwargs)

    def fail_json(self, **kwargs):
        kwargs["failed"] = True
        self._return_formatted(kwargs)
        raise ModuleFailed(kwargs)

    monkeypatch.setattr(basic.AnsibleModule, "exit_json", exit_json)
    monkeypatch.setattr(basic.AnsibleModule, "fail_json", fail_json)

    # From ansible-core 2.19, a module running inside the controller process (as it does here)
    # reports warnings and deprecations through Display rather than in its result; keep them.
    displayed = {"warnings": [], "deprecations": []}
    monkeypatch.setattr(Display, "warning", lambda self, msg, *a, **kw: displayed["warnings"].append(str(msg)))
    monkeypatch.setattr(Display, "deprecated", lambda self, msg, *a, **kw: displayed["deprecations"].append({"msg": str(msg)}))

    def run(name, check_mode=False, diff=False, **args):
        # Module warnings and deprecations are process-global in ansible-core (a list up to 2.18, a
        # dict from 2.19); each run starts clean.
        module_warnings._global_warnings.clear()
        module_warnings._global_deprecations.clear()
        displayed["warnings"][:] = []
        displayed["deprecations"][:] = []
        args.setdefault("netbox_url", netbox.base_url + netbox.prefix)
        args.setdefault("netbox_token", "secret")
        params = {"ANSIBLE_MODULE_ARGS": dict(args, _ansible_check_mode=check_mode, _ansible_diff=diff)}
        monkeypatch.setattr(basic, "_ANSIBLE_ARGS", to_bytes(json.dumps(params)))
        if hasattr(basic, "_ANSIBLE_PROFILE"):
            # ansible-core 2.19 and later also need the serialization profile the args are in.
            monkeypatch.setattr(basic, "_ANSIBLE_PROFILE", "legacy")
        module = importlib.import_module("ansible_collections.netbox.netbox.plugins.modules." + name)
        try:
            module.main()
        except ModuleFailed as exc:
            raise
        except ModuleExit as exc:
            result = exc.result
            for key in ("warnings", "deprecations"):
                if displayed[key]:
                    result[key] = list(result.get(key) or []) + displayed[key]
            return result
        raise AssertionError("module returned without exiting")

    run.failed = ModuleFailed
    return run


@pytest.fixture
def client(netbox):
    return netbox_client.NetBoxClient(netbox.base_url, "secret", transport=netbox.transport)
