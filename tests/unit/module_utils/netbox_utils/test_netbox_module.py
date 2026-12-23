# -*- coding: utf-8 -*-
# Copyright: (c) 2019, Bruno Inec (@sweenu) <bruno@inec.fr>
# Copyright: (c) 2019, Mikhail Yohman (@FragmentedPacket) <mikhail.yohman@gmail.com>
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re
from functools import partial
from pathlib import Path
from unittest.mock import MagicMock
import pytest

try:
    from ansible_collections.netbox.netbox.plugins.module_utils.netbox_dcim import (
        NB_DEVICES,
    )
    from ansible_collections.netbox.netbox.plugins.module_utils.netbox_utils import (
        NetboxModule,
    )
    from ansible_collections.netbox.netbox.tests.unit.helpers.load_data import (
        load_test_data,
    )

    MOCKER_PATCH_PATH = "ansible_collections.netbox.netbox.plugins.module_utils.netbox_utils.NetboxModule"
except ImportError:
    import sys

    # Not installed as a collection
    # Try importing relative to root directory of this ansible_modules project

    sys.path.append("plugins/module_utils")
    sys.path.append("tests")
    from netbox_dcim import NB_DEVICES
    from netbox_utils import NetboxModule
    from tests.unit.helpers.load_data import load_test_data

    MOCKER_PATCH_PATH = "netbox_utils.NetboxModule"

# The mock_netbox_module fixture replaces this method
FIND_IDS = NetboxModule._find_ids

load_relative_test_data = partial(load_test_data, Path(__file__).resolve().parent)


@pytest.fixture
def fixture_arg_spec():
    return {
        "netbox_url": "http://netbox.local/",
        "netbox_token": "0123456789",
        "data": {
            "name": "Test Device1",
            "device_role": "Core Switch",
            "device_type": "Cisco Switch",
            "manufacturer": "Cisco",
            "site": "Test Site",
            "asset_tag": "1001",
            "custom_fields": {
                "Key1": "Value1",
                "Key2": "Value2",
                "Key3": "Value3",
            },
        },
        "state": "present",
        "validate_certs": False,
        "cert": None,
        "headers": None,
    }


@pytest.fixture
def normalized_data():
    return {
        "name": "Test Device1",
        "device_role": "core-switch",
        "device_type": "cisco-switch",
        "manufacturer": "cisco",
        "site": "test-site",
        "asset_tag": "1001",
        "custom_fields": {
            "Key1": "Value1",
            "Key2": "Value2",
            "Key3": "Value3",
        },
    }


@pytest.fixture
def mock_ansible_module(fixture_arg_spec):
    module = MagicMock(name="AnsibleModule")
    module.check_mode = False
    module.params = fixture_arg_spec

    return module


@pytest.fixture
def find_ids_return():
    return {
        "name": "Test Device1",
        "role": 1,
        "device_type": 1,
        "manufacturer": 1,
        "site": 1,
        "asset_tag": "1001",
    }


@pytest.fixture
def nb_obj_mock(mocker, normalized_data):
    nb_obj = mocker.Mock(name="nb_obj_mock")
    nb_obj.delete.return_value = True
    nb_obj.update.return_value = True
    nb_obj.update.side_effect = normalized_data.update
    nb_obj.serialize.return_value = normalized_data

    return nb_obj


@pytest.fixture
def endpoint_mock(mocker, nb_obj_mock):
    endpoint = mocker.Mock(name="endpoint_mock")
    endpoint.create.return_value = nb_obj_mock

    return endpoint


@pytest.fixture
def on_creation_diff(mock_netbox_module):
    return mock_netbox_module._build_diff(
        before={"state": "absent"}, after={"state": "present"}
    )


@pytest.fixture
def on_deletion_diff(mock_netbox_module):
    return mock_netbox_module._build_diff(
        before={"state": "present"}, after={"state": "absent"}
    )


@pytest.fixture
def mock_netbox_module(mocker, mock_ansible_module, find_ids_return):
    find_ids = mocker.patch("%s%s" % (MOCKER_PATCH_PATH, "._find_ids"))
    find_ids.return_value = find_ids_return
    nb_client = mocker.Mock(name="pynetbox.api")
    nb_client.version = "2.10"
    netbox = NetboxModule(mock_ansible_module, NB_DEVICES, nb_client=nb_client)

    return netbox


@pytest.fixture
def changed_serialized_obj(nb_obj_mock):
    changed_serialized_obj = nb_obj_mock.serialize().copy()
    changed_serialized_obj["name"] += " (modified)"
    changed_serialized_obj["custom_fields"] = {
        "Key1": "NewValue1",
    }

    return changed_serialized_obj


@pytest.fixture
def on_update_diff(mock_netbox_module, nb_obj_mock, changed_serialized_obj):
    return mock_netbox_module._build_diff(
        before={
            "name": "Test Device1",
            "custom_fields": {
                "Key1": "Value1",
            },
        },
        after={
            "name": "Test Device1 (modified)",
            "custom_fields": {
                "Key1": "NewValue1",
            },
        },
    )


def test_init(mock_netbox_module, find_ids_return):
    """Test that we can get a real mock NetboxModule."""
    assert mock_netbox_module.data == find_ids_return


def test_connect_netbox_api_sets_authorization_header(mocker, mock_netbox_module):
    nb_client = mocker.Mock(name="pynetbox.api")
    nb_client.version = "4.4"
    nb_client.status.return_value = {"netbox-version": "4.4.9"}
    pynetbox_api = mocker.patch(
        "%s.pynetbox.api" % MOCKER_PATCH_PATH.rsplit(".", 1)[0], return_value=nb_client
    )

    netbox = mock_netbox_module._connect_netbox_api(
        "http://netbox.local/",
        "0123456789",
        False,
        None,
        {"X-Test-Header": "present"},
    )

    pynetbox_api.assert_called_once_with("http://netbox.local/", token="0123456789")
    assert netbox is nb_client
    assert nb_client.http_session.verify is False
    assert nb_client.http_session.headers["Authorization"] == "Token 0123456789"
    assert nb_client.http_session.headers["X-Test-Header"] == "present"


@pytest.mark.parametrize("before, after", load_relative_test_data("normalize_data"))
def test_normalize_data_returns_correct_data(mock_netbox_module, before, after):
    norm_data = mock_netbox_module._normalize_data(before)

    assert norm_data == after


@pytest.mark.parametrize("data, expected", load_relative_test_data("arg_spec_default"))
def test_remove_arg_spec_defaults(mock_netbox_module, data, expected):
    new_data = mock_netbox_module._remove_arg_spec_default(data)

    assert new_data == expected


@pytest.mark.parametrize("non_slug, expected", load_relative_test_data("slug"))
def test_to_slug_returns_valid_slug(mock_netbox_module, non_slug, expected):
    got_slug = mock_netbox_module._to_slug(non_slug)

    assert got_slug == expected


@pytest.mark.parametrize("endpoint, app", load_relative_test_data("find_app"))
def test_find_app_returns_valid_app(mock_netbox_module, endpoint, app):
    assert app == mock_netbox_module._find_app(endpoint), "app: %s, endpoint: %s" % (
        app,
        endpoint,
    )


@pytest.mark.parametrize(
    "endpoint, data, expected", load_relative_test_data("choices_id")
)
def test_change_choices_id(mocker, mock_netbox_module, endpoint, data, expected):
    fetch_choice_value = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._fetch_choice_value")
    )
    fetch_choice_value.return_value = "temp"
    new_data = mock_netbox_module._change_choices_id(endpoint, data)
    assert new_data == expected


@pytest.mark.parametrize(
    "parent, module_data, expected",
    load_relative_test_data("build_query_params_no_child"),
)
def test_build_query_params_no_child(
    mock_netbox_module, mocker, parent, module_data, expected
):
    get_query_param_id = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._get_query_param_id")
    )
    get_query_param_id.return_value = 1
    query_params = mock_netbox_module._build_query_params(parent, module_data)
    assert query_params == expected, query_params


@pytest.mark.parametrize(
    "parent, module_data, child, expected",
    load_relative_test_data("build_query_params_child"),
)
def test_build_query_params_child(
    mock_netbox_module, mocker, parent, module_data, child, expected
):
    get_query_param_id = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._get_query_param_id")
    )
    get_query_param_id.return_value = 1
    # This will need to be updated, but attempting to fix issue quickly
    fetch_choice_value = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._fetch_choice_value")
    )
    fetch_choice_value.return_value = 200

    query_params = mock_netbox_module._build_query_params(
        parent, module_data, child=child
    )
    print(query_params)
    assert query_params == expected


@pytest.mark.parametrize(
    "parent, module_data, user_query_params, expected",
    load_relative_test_data("build_query_params_user_query_params"),
)
def test_build_query_params_user_query_params(
    mock_netbox_module, mocker, parent, module_data, user_query_params, expected
):
    get_query_param_id = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._get_query_param_id")
    )
    get_query_param_id.return_value = 1
    # This will need to be updated, but attempting to fix issue quickly
    fetch_choice_value = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._fetch_choice_value")
    )
    fetch_choice_value.return_value = 200

    query_params = mock_netbox_module._build_query_params(
        parent, module_data, user_query_params
    )
    assert query_params == expected


@pytest.mark.parametrize(
    "module_bay", ["Slot 1", {"name": "Slot 1"}], ids=["string", "dict"]
)
@pytest.mark.parametrize("device", ["leaf1", {"name": "leaf1"}], ids=["string", "dict"])
@pytest.mark.parametrize("device_first", [True, False])
def test_find_ids_scopes_module_bay_to_device(
    mocker, mock_netbox_module, module_bay, device, device_first
):
    """Bay names repeat on other devices, and "Slot 1" is a part of "Slot 10"."""
    ids = {"device": 7, "module_bay": 42}
    lookup = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._nb_endpoint_get"),
        side_effect=lambda endpoint, query_params, search: mocker.Mock(id=ids[search]),
    )
    items = [("device", device), ("module_bay", module_bay)]
    data = dict(items if device_first else reversed(items))

    result = FIND_IDS(mock_netbox_module, data, None)

    assert result == ids
    queries = {call.args[2]: call.args[1] for call in lookup.call_args_list}
    assert queries["module_bay"] == {"name": "Slot 1", "device_id": 7}


def test_find_ids_keeps_device_of_module_bay(mocker, mock_netbox_module):
    ids = {"device": 7, "module_bay": 42}
    lookup = mocker.patch(
        "%s%s" % (MOCKER_PATCH_PATH, "._nb_endpoint_get"),
        side_effect=lambda endpoint, query_params, search: mocker.Mock(id=ids[search]),
    )

    FIND_IDS(
        mock_netbox_module,
        {"device": 8, "module_bay": {"name": "Slot 1", "device": "leaf1"}},
        None,
    )

    assert lookup.call_args.args[1] == {"name": "Slot 1", "device_id": 7}


def test_build_diff_returns_valid_diff(mock_netbox_module):
    before = "The state before"
    after = {"A": "more", "complicated": "state"}
    diff = mock_netbox_module._build_diff(before=before, after=after)

    assert diff == {"before": before, "after": after}


def test_create_netbox_object_check_mode_false(
    mock_netbox_module, endpoint_mock, normalized_data, on_creation_diff
):
    return_value = endpoint_mock.create().serialize()
    serialized_obj, diff = mock_netbox_module._create_netbox_object(
        endpoint_mock, normalized_data
    )
    endpoint_mock.create.assert_called_with(normalized_data)
    assert serialized_obj.serialize() == return_value
    assert diff == on_creation_diff


def test_create_netbox_object_check_mode_true(
    mock_netbox_module, endpoint_mock, normalized_data, on_creation_diff
):
    mock_netbox_module.check_mode = True
    serialized_obj, diff = mock_netbox_module._create_netbox_object(
        endpoint_mock, normalized_data
    )
    endpoint_mock.create.assert_not_called()
    assert serialized_obj == normalized_data
    assert diff == on_creation_diff


def test_delete_netbox_object_check_mode_false(
    mock_netbox_module, nb_obj_mock, on_deletion_diff
):
    mock_netbox_module.nb_object = nb_obj_mock
    diff = mock_netbox_module._delete_netbox_object()
    nb_obj_mock.delete.assert_called_once()
    assert diff == on_deletion_diff


def test_delete_netbox_object_check_mode_true(
    mock_netbox_module, nb_obj_mock, on_deletion_diff
):
    mock_netbox_module.check_mode = True
    mock_netbox_module.nb_object = nb_obj_mock
    diff = mock_netbox_module._delete_netbox_object()
    nb_obj_mock.delete.assert_not_called()
    assert diff == on_deletion_diff


def test_update_netbox_object_no_changes(mock_netbox_module, nb_obj_mock):
    mock_netbox_module.nb_object = nb_obj_mock
    unchanged_data = nb_obj_mock.serialize()
    serialized_object, diff = mock_netbox_module._update_netbox_object(unchanged_data)
    nb_obj_mock.update.assert_not_called()
    assert serialized_object == unchanged_data
    assert diff is None


def test_update_netbox_object_with_changes_check_mode_false(
    mock_netbox_module, nb_obj_mock, changed_serialized_obj, on_update_diff
):
    mock_netbox_module.nb_object = nb_obj_mock
    serialized_obj, diff = mock_netbox_module._update_netbox_object(
        changed_serialized_obj
    )
    nb_obj_mock.update.assert_called_once_with(changed_serialized_obj)
    assert serialized_obj == nb_obj_mock.serialize()
    assert diff == on_update_diff


def test_update_netbox_object_with_changes_check_mode_true(
    mock_netbox_module, nb_obj_mock, changed_serialized_obj, on_update_diff
):
    mock_netbox_module.nb_object = nb_obj_mock
    mock_netbox_module.check_mode = True
    updated_serialized_obj = nb_obj_mock.serialize().copy()
    updated_serialized_obj.update(changed_serialized_obj)

    serialized_obj, diff = mock_netbox_module._update_netbox_object(
        changed_serialized_obj
    )
    nb_obj_mock.update.assert_not_called()
    assert serialized_obj == updated_serialized_obj
    assert diff == on_update_diff


@pytest.mark.parametrize(
    ("field", "existing", "incoming"),
    [
        pytest.param("tags", [1, 2, 3], [3, 1, 2], id="tags"),
        pytest.param(
            "object_types",
            ["dcim.device", "dcim.site"],
            ["dcim.site", "dcim.device"],
            id="object_types",
        ),
        pytest.param("tagged_vlans", [10, 20, 30], [30, 20, 10], id="tagged_vlans"),
    ],
)
def test_update_netbox_object_unordered_list_is_idempotent(
    mocker, mock_netbox_module, field, existing, incoming
):
    """A reordering of an unordered m2m list field must not report a change."""
    nb_obj = mocker.Mock(name="nb_obj")
    nb_obj.serialize.return_value = {"name": "test", field: existing}
    mock_netbox_module.nb_object = nb_obj

    serialized_obj, diff = mock_netbox_module._update_netbox_object({field: incoming})

    nb_obj.update.assert_not_called()
    assert diff is None


def test_update_netbox_object_unordered_list_detects_real_change(
    mocker, mock_netbox_module
):
    """A genuine difference in an unordered m2m list field is still detected."""
    nb_obj = mocker.Mock(name="nb_obj")
    nb_obj.serialize.return_value = {"name": "test", "tags": [1, 2, 3]}
    nb_obj.update.return_value = True
    mock_netbox_module.nb_object = nb_obj

    serialized_obj, diff = mock_netbox_module._update_netbox_object({"tags": [1, 2, 4]})

    assert diff is not None
    assert diff["before"]["tags"] == {1, 2, 3}
    assert diff["after"]["tags"] == {1, 2, 4}


@pytest.mark.parametrize("version", ["2.13", "2.12", "2.11", "2.10.8", "2.10"])
def test_version_check_greater_true(mock_netbox_module, nb_obj_mock, version):
    mock_netbox_module.nb_object = nb_obj_mock
    assert mock_netbox_module._version_check_greater(version, "2.9")
    assert mock_netbox_module._version_check_greater(version, "2.9.11")


@pytest.mark.parametrize("version", ["2.9", "2.8", "2.7.12", "2.7"])
def test_version_check_greater_false(mock_netbox_module, nb_obj_mock, version):
    mock_netbox_module.nb_object = nb_obj_mock
    assert not mock_netbox_module._version_check_greater(version, "2.10")
    assert not mock_netbox_module._version_check_greater(version, "2.10.8")


@pytest.mark.parametrize("version", ["2.9", "2.8", "2.7.5", "2.7"])
def test_version_check_greater_equal_to_true(mock_netbox_module, nb_obj_mock, version):
    mock_netbox_module.nb_object = nb_obj_mock
    assert mock_netbox_module._version_check_greater(
        version, "2.7", greater_or_equal=True
    )
    assert mock_netbox_module._version_check_greater(
        version, "2.6.12", greater_or_equal=True
    )


@pytest.mark.parametrize("version", ["2.6", "2.5", "2.4"])
def test_version_check_greater_equal_to_false(mock_netbox_module, nb_obj_mock, version):
    mock_netbox_module.nb_object = nb_obj_mock
    assert not mock_netbox_module._version_check_greater(
        version, "2.7", greater_or_equal=True
    )
    assert not mock_netbox_module._version_check_greater(
        version, "2.7.7", greater_or_equal=True
    )


@pytest.mark.parametrize(
    "raw_value,expected",
    [
        ("2.6", "2.6"),
        ("2.6.", "2.6"),
        ("4.2-dev", "4.2"),
        ("4", "4"),
        ("4-dev", "4"),
        ("4.-dev", "4"),
        ("4.2.9-Docker-3.2.1", "4.2.9"),
        ("3.1.0-extra-info", "3.1.0"),
        ("10.20.30foobar", "10.20.30"),
    ],
)
def test_version_sanitize_to_true(mock_netbox_module, nb_obj_mock, raw_value, expected):
    mock_netbox_module.nb_object = nb_obj_mock
    sanitized = mock_netbox_module._version_sanitize(raw_value)
    assert sanitized == expected
    assert re.match(r"^\d+(\.\d+)*$", sanitized)


@pytest.mark.parametrize("version", [None, [], {}, "", "aa-dev", "-4", ".4", "dev-4"])
def test_version_sanitize_value_error(mock_netbox_module, nb_obj_mock, version):
    mock_netbox_module.nb_object = nb_obj_mock
    with pytest.raises(ValueError):
        mock_netbox_module._version_sanitize(version)


@pytest.mark.parametrize(
    "check_mode, nb_object",
    [
        pytest.param(
            False,
            {"id": 5, "mac_address": "00:11:22:33:44:55"},
            id="already-primary",
        ),
        pytest.param(
            True,
            {"id": 5, "mac_address": None, "primary_mac_address": None},
            id="check-mode-predicts-change-no-write",
        ),
    ],
)
def test_set_primary_mac_address_no_write(mock_netbox_module, check_mode, nb_object):
    """When the MAC is already the primary (or in check mode) no MACAddress is created
    or assigned."""
    mock_netbox_module.endpoint = "interfaces"
    mock_netbox_module.check_mode = check_mode
    mock_netbox_module.result = {"changed": False}
    mock_netbox_module.nb_object = nb_object

    mock_netbox_module._set_primary_mac_address(
        "interface", "eth0", "00:11:22:33:44:55", "dcim.interface"
    )

    mock_netbox_module.nb.dcim.mac_addresses.create.assert_not_called()
    # Idempotent already-primary makes no change; check mode predicts a change.
    assert mock_netbox_module.result["changed"] is check_mode


def test_set_primary_mac_address_creates_and_assigns(mocker, mock_netbox_module):
    """A legacy mac_address with no matching MACAddress creates one assigned to the
    interface and sets it as primary."""
    mock_netbox_module.endpoint = "interfaces"
    mock_netbox_module.check_mode = False
    mock_netbox_module.result = {"changed": False}
    mock_netbox_module.nb_object = {
        "id": 5,
        "mac_address": None,
        "primary_mac_address": None,
    }
    mock_netbox_module.nb.dcim.mac_addresses.filter.return_value = []
    created_mac = mocker.Mock()
    created_mac.id = 99
    mock_netbox_module.nb.dcim.mac_addresses.create.return_value = created_mac
    interface_record = mocker.Mock()
    mock_netbox_module.nb.dcim.interfaces.get.return_value = interface_record

    mock_netbox_module._set_primary_mac_address(
        "interface", "eth0", "00:11:22:33:44:55", "dcim.interface"
    )

    mock_netbox_module.nb.dcim.mac_addresses.create.assert_called_once_with(
        {
            "mac_address": "00:11:22:33:44:55",
            "assigned_object_type": "dcim.interface",
            "assigned_object_id": 5,
        }
    )
    interface_record.update.assert_called_once_with({"primary_mac_address": 99})
    assert mock_netbox_module.result["changed"] is True
    assert mock_netbox_module.result["diff"]["after"]["mac_address"] == (
        "00:11:22:33:44:55"
    )


def test_find_or_create_mac_address_reuses_existing(mocker, mock_netbox_module):
    """An existing MACAddress with the same address already assigned to the interface is
    reused rather than duplicated."""
    existing = mocker.Mock()
    existing.id = 7
    existing.assigned_object_type = "dcim.interface"
    existing.assigned_object_id = 5
    mock_netbox_module.nb.dcim.mac_addresses.filter.return_value = [existing]

    result = mock_netbox_module._find_or_create_mac_address(
        "00:11:22:33:44:55", "dcim.interface", 5
    )

    assert result is existing
    mock_netbox_module.nb.dcim.mac_addresses.create.assert_not_called()


@pytest.mark.parametrize(
    "prior_msg, expected_msg",
    [
        pytest.param(
            "interface eth0 already exists",
            "interface eth0 updated",
            id="already-exists-becomes-updated",
        ),
        pytest.param(
            "interface eth0 created",
            "interface eth0 created",
            id="created-preserved",
        ),
        pytest.param(None, "interface eth0 updated", id="no-prior-msg-becomes-updated"),
    ],
)
def test_mark_changed_by_mac_keeps_specific_msg(
    mock_netbox_module, prior_msg, expected_msg
):
    """Adding the primary MAC marks the interface changed but must not clobber a more
    specific message (e.g. '... created') already set by _ensure_object_exists."""
    mock_netbox_module.result = {"changed": False}
    if prior_msg is not None:
        mock_netbox_module.result["msg"] = prior_msg

    mock_netbox_module._mark_changed_by_mac("interface", "eth0")

    assert mock_netbox_module.result["changed"] is True
    assert mock_netbox_module.result["msg"] == expected_msg
