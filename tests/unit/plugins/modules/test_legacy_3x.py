# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
What netbox.netbox 3.x accepted under `data` that is not a NetBox field
name: each still works, does what it did, and is reported as deprecated
with what to write instead (schema/operations.yaml, `legacy`).
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest


def deprecations(result):
    return [d["msg"] for d in result.get("deprecations") or []]


def seed_device(netbox):
    netbox.add("NetBoxSite", name="Test Site", slug="test-site")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="Cisco Test", slug="cisco-test", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="Core Switch", slug="core-switch")
    netbox.add("NetBoxDevice", name="R1", site=1, device_type=1, role=1)


def test_alias_is_accepted_and_deprecated(run_module, netbox):
    seed_device(netbox)
    result = run_module("netbox_device", data={
        "name": "R2", "device_type": {"id": "1"}, "device_role": "Core Switch", "site": "Test Site", "status": "Staged",
    })
    assert result["changed"]
    assert netbox.get("NetBoxDevice", 2)["role"] == 1
    assert any("device_role" in d for d in deprecations(result))
    # A rerun with the old name is still a no-op.
    assert not run_module("netbox_device", data={"name": "R2", "device_role": "Core Switch", "site": "Test Site"})["changed"]


def test_alias_can_clear(run_module, netbox):
    seed_device(netbox)
    netbox.add("NetBoxDeviceRole", name="Spare", slug="spare")
    netbox.add("NetBoxVirtualMachine", name="vm1", status="active", role=2)
    result = run_module("netbox_virtual_machine", data={"name": "vm1", "virtual_machine_role": None})
    assert result["changed"]
    assert netbox.get("NetBoxVirtualMachine", 1)["role"] is None


def test_wrap_single_into_list(run_module, netbox):
    netbox.add("NetBoxContactGroup", name="Ops", slug="ops")
    result = run_module("netbox_contact", data={"name": "Ann", "contact_group": "Ops"})
    assert netbox.get("NetBoxContact", 1)["groups"] == [1]
    assert any("contact_group" in d and "groups" in d for d in deprecations(result))


def test_polymorphic_shorthand(run_module, netbox):
    netbox.add("NetBoxSite", name="Test Site", slug="test-site")
    netbox.add("NetBoxClusterType", name="VMware", slug="vmware")
    result = run_module("netbox_cluster", data={"name": "c1", "cluster_type": "VMware", "site": "Test Site"})
    stored = netbox.get("NetBoxCluster", 1)
    assert (stored["scope_type"], stored["scope_id"], stored["type"]) == ("dcim.site", 1, 1)
    assert any("site" in d and "scope" in d for d in deprecations(result))
    assert not run_module("netbox_cluster", data={"name": "c1", "cluster_type": "VMware", "site": "Test Site"})["changed"]


def test_ip_interface_shorthand(run_module, netbox):
    seed_device(netbox)
    netbox.add("NetBoxInterface", name="GigabitEthernet1", device=1, type="1000base-t")
    result = run_module("netbox_ip_address", data={
        "address": "10.0.0.1/24", "interface": {"name": "GigabitEthernet1", "device": "R1"}, "family": 4,
    })
    stored = netbox.get("NetBoxIPAddress", 1)
    assert (stored["assigned_object_type"], stored["assigned_object_id"]) == ("dcim.interface", 1)
    assert any("family" in w for w in result.get("warnings") or [])


def test_contact_assignment_object_name(run_module, netbox):
    netbox.add("NetBoxSite", name="Test Site", slug="test-site")
    netbox.add("NetBoxContact", name="Ann")
    netbox.add("NetBoxContactRole", name="Owner", slug="owner")
    data = {"object_type": "site", "object_name": "Test Site", "contact": "Ann", "role": "Owner"}
    result = run_module("netbox_contact_assignment", data=data)
    stored = netbox.get("NetBoxContactAssignment", 1)
    assert (stored["object_type"], stored["object_id"]) == ("dcim.site", 1)
    assert any("object_name" in d for d in deprecations(result))
    assert not run_module("netbox_contact_assignment", data=data)["changed"]


def test_cable_ends(run_module, netbox):
    seed_device(netbox)
    netbox.add("NetBoxDevice", name="R2", site=1, device_type=1, role=1)
    netbox.add("NetBoxInterface", name="eth0", device=1, type="1000base-t")
    netbox.add("NetBoxInterface", name="eth0", device=2, type="1000base-t")
    result = run_module("netbox_cable", data={
        "termination_a_type": "dcim.interface", "termination_a": {"device": "R1", "name": "eth0"},
        "termination_b_type": "dcim.interface", "termination_b": {"device": "R2", "name": "eth0"},
        "status": "connected",
    })
    stored = netbox.get("NetBoxCable", 1)
    assert stored["a_terminations"] == [{"object_type": "dcim.interface", "object_id": 1}]
    assert stored["b_terminations"] == [{"object_type": "dcim.interface", "object_id": 2}]
    assert any("termination_a" in d for d in deprecations(result))


def test_front_port_rear_port_pair(run_module, netbox):
    seed_device(netbox)
    netbox.add("NetBoxRearPort", name="rp1", device=1, type="8p8c", positions=4)
    run_module("netbox_front_port", data={"device": "R1", "name": "fp1", "type": "8p8c", "rear_port": "rp1", "rear_port_position": 2})
    assert netbox.get("NetBoxFrontPort", 1)["rear_ports"] == [{"rear_port": 1, "rear_port_position": 2}]


def test_vlan_group_vid_bounds(run_module, netbox):
    run_module("netbox_vlan_group", data={"name": "g1", "min_vid": 100, "max_vid": 200})
    assert netbox.get("NetBoxVLANGroup", 1)["vid_ranges"] == [[100, 200]]
    run_module("netbox_vlan_group", data={"name": "g2", "max_vid": 300})
    assert netbox.get("NetBoxVLANGroup", 2)["vid_ranges"] == [[1, 300]]


def test_custom_field_ui_visibility_split(run_module, netbox):
    result = run_module("netbox_custom_field", data={
        "name": "cf1", "content_types": ["dcim.device"], "type": "text", "ui_visibility": "read-only",
    })
    stored = netbox.get("NetBoxCustomField", 1)
    assert (stored["ui_visible"], stored["ui_editable"], stored["object_types"]) == ("always", "no", ["dcim.device"])
    assert any("ui_visibility" in d for d in deprecations(result))
    with pytest.raises(run_module.failed, match="is not one of"):
        run_module("netbox_custom_field", data={"name": "cf2", "content_types": ["dcim.device"], "type": "text", "ui_visibility": "sometimes"})


def test_ip_prefix_means_allocate(run_module, netbox):
    netbox.add("NetBoxPrefix", prefix="10.1.0.0/30")
    first = run_module("netbox_ip_address", data={"prefix": "10.1.0.0/30"}, state="new")
    assert first["changed"] and first["ip_address"]["address"] == "10.1.0.1/30"
    assert any("allocate_from.prefix" in d for d in deprecations(first))
    second = run_module("netbox_ip_address", data={"prefix": "10.1.0.0/30"}, state="new")
    assert second["ip_address"]["address"] == "10.1.0.2/30"


def test_prefix_first_available(run_module, netbox):
    netbox.add("NetBoxPrefix", prefix="10.2.0.0/24")
    result = run_module("netbox_prefix", data={"parent": "10.2.0.0/24", "prefix_length": 26}, first_available=True)
    assert result["changed"] and result["prefix"]["prefix"] == "10.2.0.0/26"
    assert result["msg"] == "prefix 10.2.0.0/26 created"
    # 3.x allocated another one on every run; so does the deprecated form.
    again = run_module("netbox_prefix", data={"parent": "10.2.0.0/24", "prefix_length": 26}, first_available=True)
    assert again["changed"] and again["prefix"]["prefix"] == "10.2.0.64/26"
    assert any("allocates on every run" in d for d in deprecations(again))
    ignored = run_module("netbox_prefix", data={"prefix": "10.3.0.0/24", "parent": "10.2.0.0/24", "prefix_length": 26})
    assert ignored["changed"] and ignored["prefix"]["prefix"] == "10.3.0.0/24"
    assert any("ignored without first_available" in w for w in ignored.get("warnings") or [])


def test_dropped_field_is_warned_about_not_sent(run_module, netbox):
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    result = run_module("netbox_platform", data={"name": "ios", "manufacturer": "M", "napalm_driver": "ios"})
    assert result["changed"]
    assert "napalm_driver" not in netbox.requests[-1].body
    assert any("napalm_driver" in w for w in result.get("warnings") or [])
    assert any("napalm_driver" in d for d in deprecations(result))


def test_legacy_option_is_deprecated(run_module, netbox):
    seed_device(netbox)
    result = run_module("netbox_interface", data={"device": "R1", "name": "eth0", "type": "1000base-t"}, update_vc_child=True)
    assert result["changed"]
    assert any("update_vc_child" in d for d in deprecations(result))


def test_scope_named_beside_its_type(run_module, netbox):
    """3.x wrote `scope_type: dcim.site` and `scope: Test Site`; the type half says what the name is."""
    netbox.add("NetBoxSite", name="Test Site", slug="test-site")
    result = run_module("netbox_prefix", data={"prefix": "10.156.0.0/19", "scope_type": "dcim.site", "scope": "Test Site"})
    stored = netbox.get("NetBoxPrefix", 1)
    assert (stored["scope_type"], stored["scope_id"]) == ("dcim.site", 1)
    assert not run_module("netbox_prefix", data={"prefix": "10.156.0.0/19", "scope_type": "dcim.site", "scope": "Test Site"})["changed"]


def test_legacy_names_inside_filters(run_module, netbox):
    netbox.add("NetBoxSite", name="Test Site", slug="test-site")
    netbox.add("NetBoxVLANGroup", name="Test Vlan Group", slug="test-vlan-group")
    netbox.add("NetBoxVLAN", name="Test VLAN", vid=100, group=1)
    result = run_module("netbox_prefix", data={"prefix": "10.1.0.0/24", "vlan": {"name": "Test VLAN", "vlan_group": "Test Vlan Group"}})
    assert netbox.get("NetBoxPrefix", 1)["vlan"] == 1
    assert any("vlan_group" in d and "group" in d for d in deprecations(result))


def test_empty_device_name_gets_a_uuid_as_in_3x(run_module, netbox):
    seed_device(netbox)
    result = run_module("netbox_device", data={"name": "", "device_type": {"id": 1}, "role": "Core Switch", "site": "Test Site"})
    assert result["changed"] and len(result["device"]["name"]) == 36 and "-" in result["device"]["name"]
    assert any("unnamed" in d for d in deprecations(result))


def test_component_filters_beside_their_type(run_module, netbox):
    """3.x wrote `component_type: dcim.interface` and `component: {device: ..., name: ...}`."""
    seed_device(netbox)
    netbox.add("NetBoxInterface", name="eth0", device=1, type="1000base-t")
    result = run_module("netbox_inventory_item", data={
        "device": "R1", "name": "sfp", "component_type": "dcim.interface", "component": {"device": "R1", "name": "eth0"},
    })
    stored = netbox.get("NetBoxInventoryItem", 1)
    assert result["changed"] and (stored["component_type"], stored["component_id"]) == ("dcim.interface", 1)


def test_update_vc_child_finds_the_interface_across_the_chassis(run_module, netbox):
    seed_device(netbox)  # R1 is device 1
    netbox.add("NetBoxVirtualChassis", name="stack", master=1)
    netbox.get("NetBoxDevice", 1)["virtual_chassis"] = 1
    netbox.add("NetBoxDevice", name="R1-member", site=1, device_type=1, role=1, virtual_chassis=1)
    netbox.add("NetBoxInterface", name="Ethernet2/2", device=2, type="1000base-t")
    result = run_module("netbox_interface", data={"device": "R1", "name": "Ethernet2/2", "description": "from the master"}, update_vc_child=True)
    assert result["changed"] and result["msg"] == "interface Ethernet2/2 updated"
    stored = netbox.get("NetBoxInterface", 1)
    assert stored["description"] == "from the master" and stored["device"] == 2  # it stays on the member
    assert any("update_vc_child" in d for d in deprecations(result))
    # Without the option, the master gets an interface of its own, as asked.
    created = run_module("netbox_interface", data={"device": "R1", "name": "Ethernet2/2", "type": "1000base-t"})
    assert created["msg"] == "interface Ethernet2/2 created" and netbox.get("NetBoxInterface", 2)["device"] == 1
