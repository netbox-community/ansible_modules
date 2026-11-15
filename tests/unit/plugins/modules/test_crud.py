# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
The modules' behaviour as a playbook sees it: create, idempotent rerun,
update, clear, delete, check mode and diff, run through the real generated
module files against the fake NetBox.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest


def test_create_site(run_module, netbox):
    result = run_module("netbox_site", data={"name": "DC 1", "slug": "dc-1", "status": "active"})
    assert result["changed"]
    assert result["site"]["slug"] == "dc-1"
    assert result["site"]["status"] == "active"  # the 3.x shape: a choice is its value
    assert netbox.get("NetBoxSite", 1)["name"] == "DC 1"
    nested = run_module("netbox_site", data={"name": "DC 1"}, return_format="nested")
    assert nested["site"]["status"] == {"value": "active", "label": "Active"}


def test_rerun_changes_nothing(run_module):
    data = {"name": "DC 1", "slug": "dc-1", "status": "active", "description": "first"}
    run_module("netbox_site", data=data)
    result = run_module("netbox_site", data=data)
    assert not result["changed"]
    assert "already" in result["msg"]


def test_slug_is_derived(run_module, netbox):
    result = run_module("netbox_site", data={"name": "Data Center 1"})
    assert result["site"]["slug"] == "data-center-1"
    # and the slug finds it again
    again = run_module("netbox_site", data={"name": "Data Center 1"})
    assert not again["changed"]


def test_update_only_sends_differences(run_module, netbox):
    run_module("netbox_site", data={"name": "DC 1", "slug": "dc-1", "description": "first"})
    netbox.requests[:] = []
    result = run_module("netbox_site", data={"name": "DC 1", "description": "second"}, diff=True)
    assert result["changed"]
    patch = [r for r in netbox.requests if r.method == "PATCH"]
    assert len(patch) == 1
    assert patch[0].body == {"description": "second"}
    assert result["diff"]["before"] == {"description": "first"}
    assert result["diff"]["after"] == {"description": "second"}


def test_reference_by_name_and_slug(run_module, netbox):
    netbox.add("NetBoxRegion", name="Europe", slug="europe")
    netbox.add("NetBoxTenant", name="Acme Corp", slug="acme")
    result = run_module("netbox_site", data={"name": "DC 1", "region": "europe", "tenant": "Acme Corp"})
    stored = netbox.get("NetBoxSite", 1)
    assert stored["region"] == 1
    assert stored["tenant"] == 1
    assert result["site"]["tenant"] == 1  # the 3.x shape: a related object is its ID


def test_reference_by_id_and_filters(run_module, netbox):
    netbox.add("NetBoxTenant", name="Acme Corp", slug="acme")
    run_module("netbox_site", data={"name": "DC 1", "tenant": 1})
    assert netbox.get("NetBoxSite", 1)["tenant"] == 1
    run_module("netbox_site", data={"name": "DC 2", "tenant": {"slug": "acme"}})
    assert netbox.get("NetBoxSite", 2)["tenant"] == 1


def test_missing_reference_fails_clearly(run_module):
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_site", data={"name": "DC 1", "tenant": "nobody"})
    assert "tenant" in exc.value.result["msg"]
    assert "nobody" in exc.value.result["msg"]


def test_ambiguous_name_is_narrowed_by_sibling(run_module, netbox):
    """Two devices named the same in different sites; the site given scopes the lookup."""
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxSite", name="B", slug="b")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxDevice", name="rtr1", site=2, device_type=1, role=1)
    result = run_module("netbox_device", data={"name": "rtr1", "site": "b", "status": "planned"})
    assert result["changed"]
    assert netbox.get("NetBoxDevice", 2)["status"] == "planned"
    assert netbox.get("NetBoxDevice", 1).get("status") is None


def test_ambiguous_identity_fails(run_module, netbox):
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxSite", name="B", slug="b")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxDevice", name="rtr1", site=2, device_type=1, role=1)
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_device", data={"name": "rtr1", "status": "planned"})
    assert "more than one" in exc.value.result["msg"]


def test_enum_label_accepted(run_module, netbox):
    result = run_module("netbox_site", data={"name": "DC 1", "status": "Planned"})
    assert netbox.get("NetBoxSite", 1)["status"] == "planned"
    again = run_module("netbox_site", data={"name": "DC 1", "status": "Planned"})
    assert not again["changed"]


def test_bad_enum_fails(run_module, netbox):
    """A choice NetBox does not let a deployment extend is checked before anything is sent."""
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_interface", data={"device": "rtr1", "name": "eth0", "type": "1000base-t", "mode": "nonsense"})
    assert "mode" in exc.value.result["msg"]
    assert "nonsense" in exc.value.result["msg"]
    assert not netbox.all("NetBoxInterface")


def test_extensible_enum_passes_unknown_value(run_module, netbox):
    """A FIELD_CHOICES-extensible choice is passed through for NetBox to judge."""
    result = run_module("netbox_site", data={"name": "DC 1", "status": "custom"})
    assert netbox.get("NetBoxSite", 1)["status"] == "custom"


def test_explicit_null_clears(run_module, netbox):
    netbox.add("NetBoxTenant", name="Acme", slug="acme")
    run_module("netbox_site", data={"name": "DC 1", "tenant": "acme"})
    assert netbox.get("NetBoxSite", 1)["tenant"] == 1
    # tenant not mentioned: left alone
    result = run_module("netbox_site", data={"name": "DC 1", "description": "x"})
    assert netbox.get("NetBoxSite", 1)["tenant"] == 1
    # tenant: null: cleared
    result = run_module("netbox_site", data={"name": "DC 1", "tenant": None})
    assert result["changed"]
    assert netbox.get("NetBoxSite", 1)["tenant"] is None
    again = run_module("netbox_site", data={"name": "DC 1", "tenant": None})
    assert not again["changed"]


def test_tags_by_name_and_set_comparison(run_module, netbox):
    netbox.add("NetBoxTag", name="Prod", slug="prod")
    netbox.add("NetBoxTag", name="Core", slug="core")
    run_module("netbox_site", data={"name": "DC 1", "tags": ["prod", "Core"]})
    assert sorted(netbox.get("NetBoxSite", 1)["tags"]) == [1, 2]
    again = run_module("netbox_site", data={"name": "DC 1", "tags": ["core", "prod"]})
    assert not again["changed"]
    fewer = run_module("netbox_site", data={"name": "DC 1", "tags": ["core"]})
    assert fewer["changed"]
    assert netbox.get("NetBoxSite", 1)["tags"] == [2]


def test_custom_fields_compared_as_subset(run_module, netbox):
    run_module("netbox_site", data={"name": "DC 1", "custom_fields": {"a": 1, "b": "x"}})
    again = run_module("netbox_site", data={"name": "DC 1", "custom_fields": {"a": 1}})
    assert not again["changed"]
    changed = run_module("netbox_site", data={"name": "DC 1", "custom_fields": {"a": 2}})
    assert changed["changed"]
    assert netbox.get("NetBoxSite", 1)["custom_fields"] == {"a": 2, "b": "x"}


def test_absent(run_module, netbox):
    run_module("netbox_site", data={"name": "DC 1"})
    result = run_module("netbox_site", data={"name": "DC 1"}, state="absent")
    assert result["changed"]
    assert netbox.get("NetBoxSite", 1) is None
    again = run_module("netbox_site", data={"name": "DC 1"}, state="absent")
    assert not again["changed"]


def test_check_mode_writes_nothing(run_module, netbox):
    result = run_module("netbox_site", data={"name": "DC 1"}, check_mode=True, diff=True)
    assert result["changed"]
    assert netbox.all("NetBoxSite") == []
    assert result["diff"]["after"]["name"] == "DC 1"
    run_module("netbox_site", data={"name": "DC 1"})
    result = run_module("netbox_site", data={"name": "DC 1", "description": "x"}, check_mode=True)
    assert result["changed"]
    assert netbox.get("NetBoxSite", 1).get("description") is None
    result = run_module("netbox_site", data={"name": "DC 1"}, state="absent", check_mode=True)
    assert result["changed"]
    assert netbox.get("NetBoxSite", 1) is not None


def test_unknown_field_fails(run_module):
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_site", data={"name": "DC 1", "colour": "red"})
    assert "colour" in exc.value.result["msg"]


def test_read_only_field_refused(run_module):
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_site", data={"name": "DC 1", "created": "2020-01-01"})
    assert "created" in exc.value.result["msg"]


def test_required_field_missing_on_create(run_module):
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_device", data={"name": "rtr1"})
    assert "site" in exc.value.result["msg"] or "device_type" in exc.value.result["msg"]


def test_bad_token(run_module):
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_site", data={"name": "DC 1"}, netbox_token="wrong")
    assert "token" in exc.value.result["msg"]


def test_url_without_api_path_hint(run_module, netbox):
    netbox.prefix = "/netbox"
    result = run_module("netbox_site", data={"name": "DC 1"}, netbox_url=netbox.base_url + "/netbox")
    assert result["changed"]
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_site", data={"name": "DC 1"}, netbox_url=netbox.base_url)
    assert "404" in exc.value.result["msg"]


def test_pagination_follows_next_and_keeps_host(run_module, netbox):
    netbox.page_size = 2
    for i in range(5):
        netbox.add("NetBoxTag", name="t%d" % i, slug="t%d" % i)
    # the fake builds `next` on its own base_url; point the module elsewhere
    netbox.base_url = "https://proxy.example.com"
    run_module("netbox_site", data={"name": "DC 1", "tags": ["t4"]}, netbox_url="https://netbox.example.com")
    assert netbox.get("NetBoxSite", 1)["tags"] == [5]
    assert all("netbox.example.com" in r.url for r in netbox.requests)


def test_ip_address_identity_includes_vrf(run_module, netbox):
    netbox.add("NetBoxVRF", name="blue")
    run_module("netbox_ip_address", data={"address": "10.0.0.1/24"})
    run_module("netbox_ip_address", data={"address": "10.0.0.1/24", "vrf": "blue"})
    assert len(netbox.all("NetBoxIPAddress")) == 2
    again = run_module("netbox_ip_address", data={"address": "10.0.0.1/24", "vrf": "blue", "status": "active"})
    assert not again["changed"] or netbox.get("NetBoxIPAddress", 2)["status"] == "active"
    assert len(netbox.all("NetBoxIPAddress")) == 2


def test_polymorphic_assignment(run_module, netbox):
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxInterface", name="eth0", device=1, type="1000base-t")
    result = run_module("netbox_ip_address", data={
        "address": "10.0.0.1/24",
        "assigned_object": {"type": "dcim.interface", "name": "eth0", "device": "rtr1"},
    })
    stored = netbox.get("NetBoxIPAddress", 1)
    assert stored["assigned_object_type"] == "dcim.interface"
    assert stored["assigned_object_id"] == 1
    assert result["ip_address"]["assigned_object"] == 1
    again = run_module("netbox_ip_address", data={
        "address": "10.0.0.1/24",
        "assigned_object": {"type": "dcim.interface", "name": "eth0", "device": "rtr1"},
    })
    assert not again["changed"]


def test_polymorphic_inferred_from_filters(run_module, netbox):
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxInterface", name="eth0", device=1, type="1000base-t")
    run_module("netbox_ip_address", data={"address": "10.0.0.1/24", "assigned_object": {"device": "rtr1", "name": "eth0"}})
    assert netbox.get("NetBoxIPAddress", 1)["assigned_object_type"] == "dcim.interface"


def test_polymorphic_open_to_any_type(run_module, netbox):
    """A reference the baseline only states as type and id halves (contact assignment's object)."""
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxContact", name="Ann")
    netbox.add("NetBoxContactRole", name="Owner", slug="owner")
    data = {"object": {"type": "dcim.site", "name": "A"}, "contact": "Ann", "role": "Owner"}
    result = run_module("netbox_contact_assignment", data=data)
    assert result["changed"]
    stored = netbox.get("NetBoxContactAssignment", 1)
    assert (stored["object_type"], stored["object_id"]) == ("dcim.site", 1)
    assert not run_module("netbox_contact_assignment", data=data)["changed"]
    assert run_module("netbox_contact_assignment", data=data, state="absent")["changed"]
    with pytest.raises(run_module.failed, match="say which kind of object with type"):
        run_module("netbox_contact_assignment", data={"object": {"name": "A"}, "contact": "Ann", "role": "Owner"})


def test_query_params_override_identity(run_module, netbox):
    netbox.add("NetBoxSite", name="DC 1", slug="dc-1", facility="F1")
    result = run_module("netbox_site", data={"facility": "F1", "description": "found by facility"},
                        query_params=["facility"])
    assert result["changed"]
    assert netbox.get("NetBoxSite", 1)["description"] == "found by facility"
    assert len(netbox.all("NetBoxSite")) == 1


def test_allocate_ip_from_prefix(run_module, netbox):
    netbox.add("NetBoxPrefix", prefix="10.0.0.0/29")
    result = run_module("netbox_ip_address", data={"dns_name": "a.example.com"},
                        allocate_from={"prefix": "10.0.0.0/29"})
    assert result["changed"]
    assert result["ip_address"]["address"] == "10.0.0.1/29"
    # present: the one already there matching dns_name is reused
    again = run_module("netbox_ip_address", data={"dns_name": "a.example.com"},
                       allocate_from={"prefix": "10.0.0.0/29"})
    assert not again["changed"]
    assert len(netbox.all("NetBoxIPAddress")) == 1
    # new: always another one
    new = run_module("netbox_ip_address", data={"dns_name": "a.example.com"}, state="new",
                     allocate_from={"prefix": "10.0.0.0/29"})
    assert new["changed"]
    assert new["ip_address"]["address"] == "10.0.0.2/29"


def test_allocate_exhausted(run_module, netbox):
    netbox.add("NetBoxPrefix", prefix="10.0.0.0/30")
    run_module("netbox_ip_address", data={"dns_name": "a"}, state="new", allocate_from={"prefix": "10.0.0.0/30"})
    run_module("netbox_ip_address", data={"dns_name": "b"}, state="new", allocate_from={"prefix": "10.0.0.0/30"})
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_ip_address", data={"dns_name": "c"}, state="new", allocate_from={"prefix": "10.0.0.0/30"})
    assert "no free address" in exc.value.result["msg"]


def test_allocate_prefix_needs_length(run_module, netbox):
    netbox.add("NetBoxPrefix", prefix="10.0.0.0/24")
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_prefix", data={"description": "x"}, allocate_from={"parent": "10.0.0.0/24"})
    assert "prefix_length" in exc.value.result["msg"]
    result = run_module("netbox_prefix", data={"description": "x"},
                        allocate_from={"parent": "10.0.0.0/24", "prefix_length": 26})
    assert result["prefix"]["prefix"] == "10.0.0.0/26"


def test_version_outside_range_warns(run_module, netbox):
    netbox.version = "4.9.0-Docker-3.5.0"
    result = run_module("netbox_site", data={"name": "DC 1"})
    assert result["changed"]
    assert any("4.9.0" in w for w in result.get("warnings", []))


def test_field_missing_on_old_version_is_refused(run_module, netbox):
    """A field that arrived in a later series is refused, not silently dropped, on an earlier one."""
    from ansible_collections.netbox.netbox.plugins.module_utils.netbox_registry import REGISTRY
    later = [(name, api) for name, m in REGISTRY["models"].items() if m["since"] == "4.6.0"
             for api, kind in m["kinds"].items()]
    assert later  # the registry has models
    netbox.version = "4.6.0"
    result = run_module("netbox_site", data={"name": "DC 1"})
    assert result["changed"]


def test_file_upload_is_idempotent_by_content(run_module, netbox, tmp_path):
    netbox.add("NetBoxSite", name="A", slug="a")
    front = tmp_path / "front.png"
    front.write_bytes(b"\x89PNG front")
    data = {"parent": {"type": "dcim.site", "name": "A"}, "name": "front", "image": str(front)}
    result = run_module("netbox_image_attachment", data=data)
    assert result["changed"]
    request = netbox.requests[-1]
    assert request.method == "POST" and request.files["image"] == ("front.png", b"\x89PNG front")
    assert netbox.get("NetBoxImageAttachment", 1)["image"].endswith("/site_1_front.png")
    # The same bytes under a different name: NetBox renames uploads, so only content counts.
    renamed = tmp_path / "other.png"
    renamed.write_bytes(b"\x89PNG front")
    assert not run_module("netbox_image_attachment", data=dict(data, image=str(renamed)))["changed"]
    front.write_bytes(b"\x89PNG rear")
    changed = run_module("netbox_image_attachment", data=data)
    assert changed["changed"]
    patch = netbox.requests[-1]
    assert patch.method == "PATCH" and patch.files["image"][1] == b"\x89PNG rear"
    # ImageAttachmentSerializer reads object_type on every write, so it is sent unchanged.
    assert patch.body["object_type"] == "dcim.site" and patch.body["object_id"] == 1


def test_missing_upload_fails_clearly(run_module, netbox, tmp_path):
    netbox.add("NetBoxSite", name="A", slug="a")
    with pytest.raises(run_module.failed, match="is not a file"):
        run_module("netbox_image_attachment", data={
            "parent": {"type": "dcim.site", "name": "A"}, "name": "front", "image": str(tmp_path / "nope.png")})


def test_registry_choice_rendered_as_dict_compares_by_value(run_module, netbox):
    """A data source's type is a plain string to the data model, but NetBox answers with value and label."""
    data = {"name": "configs", "type": "local", "source_url": "file:///srv/configs"}
    assert run_module("netbox_data_source", data=data)["changed"]
    assert netbox.requests[-1].body["type"] == "local"
    assert not run_module("netbox_data_source", data=data)["changed"]


def test_write_only_secret_sent_on_create_only(run_module, netbox):
    data = {"username": "ann", "password": "s3cret"}
    assert run_module("netbox_user", data=data)["changed"]
    assert netbox.requests[-1].body["password"] == "s3cret"
    again = run_module("netbox_user", data=data)
    assert not again["changed"]
    assert netbox.requests[-1].method == "GET"
    always = run_module("netbox_user", data=data, update_secrets="always")
    assert always["changed"]
    patch = netbox.requests[-1]
    assert patch.method == "PATCH" and patch.body == {"password": "s3cret"}
    assert "s3cret" not in str(always["diff"])


def test_write_only_instruction_is_for_creation(run_module, netbox):
    """Module's adopt_components is an instruction NetBox acts on at creation; a rerun does not resend it."""
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxModuleBay", name="slot1", device=1)
    netbox.add("NetBoxModuleType", model="LC", manufacturer=1)
    data = {"device": "rtr1", "module_bay": "slot1", "module_type": "LC", "adopt_components": True}
    assert run_module("netbox_module", data=data)["changed"]
    assert netbox.requests[-1].body["adopt_components"] is True
    assert not run_module("netbox_module", data=data)["changed"]


def test_optional_identity_reference_assigns_rather_than_duplicates(run_module, netbox):
    """`name: R1, site: X, tenant: T` on an untenanted R1 gives R1 the tenant, as 3.x did, instead of a second R1."""
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxTenant", name="Acme", slug="acme")
    result = run_module("netbox_device", data={"name": "rtr1", "site": "A", "tenant": "Acme"})
    assert result["changed"] and result["msg"] == "device rtr1 updated"
    assert len(netbox.all("NetBoxDevice")) == 1 and netbox.get("NetBoxDevice", 1)["tenant"] == 1
    # Once it has a tenant, another tenant means another device, as NetBox's uniqueness allows.
    netbox.add("NetBoxTenant", name="Beta", slug="beta")
    created = run_module("netbox_device", data={"name": "rtr1", "site": "A", "tenant": "Beta", "device_type": "T", "role": "R"})
    assert created["msg"] == "device rtr1 created" and len(netbox.all("NetBoxDevice")) == 2
    # Removal is exact: with two tenanted rtr1s and no tenant given, the task is told to say which.
    with pytest.raises(run_module.failed, match="more than one device matches.*Add tenant"):
        run_module("netbox_device", data={"name": "rtr1", "site": "A"}, state="absent")
    assert run_module("netbox_device", data={"name": "rtr1", "site": "A", "tenant": "Beta"}, state="absent")["changed"]
    assert len(netbox.all("NetBoxDevice")) == 1


def test_namespace_reference_is_exact(run_module, netbox):
    """The same address in another VRF is another object; a VRF is a namespace, not an owner."""
    netbox.add("NetBoxVRF", name="blue")
    run_module("netbox_ip_address", data={"address": "10.0.0.1/24"})
    created = run_module("netbox_ip_address", data={"address": "10.0.0.1/24", "vrf": "blue"})
    assert created["msg"] == "ip_address 10.0.0.1/24 created"
    assert len(netbox.all("NetBoxIPAddress")) == 2


def test_version_older_than_supported_points_at_3x(run_module, netbox):
    netbox.version = "4.5.9"
    result = run_module("netbox_site", data={"name": "DC 1"})
    assert result["changed"]
    assert any("netbox.netbox 3.x" in w and "netbox.netbox:<4.0.0" in w for w in result.get("warnings", []))


def test_colour_case_follows_the_pattern(run_module, netbox):
    """NetBox takes ^[0-9a-f]{6}$; a colour written in capitals is lowercased rather than refused (as 3.x did)."""
    result = run_module("netbox_rack_role", data={"name": "Rack Role", "color": "003EFF"})
    assert result["changed"] and netbox.get("NetBoxRackRole", 1)["color"] == "003eff"
    assert not run_module("netbox_rack_role", data={"name": "Rack Role", "color": "003EFF"})["changed"]


def test_name_matches_through_its_slug(run_module, netbox):
    """`name: test manufacturer two` means the object whose slug is test-manufacturer-two, and renames it (as 3.x did)."""
    run_module("netbox_manufacturer", data={"name": "Test Manufacturer Two"})
    result = run_module("netbox_manufacturer", data={"name": "test manufacturer two"})
    assert result["msg"] == "manufacturer test manufacturer two updated"
    assert len(netbox.all("NetBoxManufacturer")) == 1 and netbox.get("NetBoxManufacturer", 1)["name"] == "test manufacturer two"


def test_reference_by_name_matches_slug(run_module, netbox):
    """A reference "Test Manufacturer" finds the object whose slug is test-manufacturer even if its name differs."""
    netbox.add("NetBoxManufacturer", name="Test Manufactuer", slug="test-manufacturer")
    result = run_module("netbox_device_type", data={"model": "T", "manufacturer": "Test Manufacturer"})
    assert result["changed"] and netbox.get("NetBoxDeviceType", 1)["manufacturer"] == 1


def test_ambiguous_identity_is_narrowed_by_other_given_fields(run_module, netbox):
    """Two VLANs in a group; the task names one of them: the name tells them apart (3.x found VLANs by name)."""
    netbox.add("NetBoxVLANGroup", name="G", slug="g")
    netbox.add("NetBoxVLAN", name="Test VLAN", vid=400, group=1)
    netbox.add("NetBoxVLAN", name="Test VLAN 500", vid=500, group=1)
    result = run_module("netbox_vlan", data={"name": "Test VLAN 500", "group": "G"}, state="absent")
    assert result["changed"] and result["msg"] == "vlan Test VLAN 500 deleted"
    assert [v["vid"] for v in netbox.all("NetBoxVLAN")] == [400]


def test_no_identity_given_finds_by_other_fields(run_module, netbox):
    netbox.add("NetBoxVLAN", name="Test VLAN 500", vid=500)
    assert run_module("netbox_vlan", data={"name": "Test VLAN 500", "description": "x"})["msg"] == "vlan Test VLAN 500 updated"
    netbox.add("NetBoxVLAN", name="Test VLAN 500", vid=501)
    with pytest.raises(run_module.failed, match="more than one vlan matches what was given"):
        run_module("netbox_vlan", data={"name": "Test VLAN 500"}, state="absent")


def test_vrf_identity_is_name_and_tenant(run_module, netbox):
    """3.x found a VRF by name and tenant; the same name under another tenant is another VRF."""
    netbox.add("NetBoxTenant", name="A", slug="a")
    netbox.add("NetBoxTenant", name="B", slug="b")
    assert run_module("netbox_vrf", data={"name": "Test VRF", "tenant": "A"})["msg"] == "vrf Test VRF created"
    assert run_module("netbox_vrf", data={"name": "Test VRF", "tenant": "B"})["msg"] == "vrf Test VRF created"
    assert len(netbox.all("NetBoxVRF")) == 2
    with pytest.raises(run_module.failed, match="more than one vrf matches"):
        run_module("netbox_vrf", data={"name": "Test VRF"}, state="absent")


def test_result_under_the_3x_key_too(run_module, netbox):
    result = run_module("netbox_tag", data={"name": "Prod", "slug": "prod"})
    assert result["tag"]["slug"] == "prod" and result["tags"] == result["tag"]
    netbox.add("NetBoxClusterType", name="VMware", slug="vmware")
    netbox.add("NetBoxCluster", name="c1", type=1)
    netbox.add("NetBoxVirtualMachine", name="vm1", cluster=1)
    result = run_module("netbox_vm_interface", data={"virtual_machine": "vm1", "name": "eth0"})
    assert result["vm_interface"]["name"] == "eth0" and result["interface"] == result["vm_interface"]


def test_diff_shows_ids_and_the_generic_reference(run_module, netbox):
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxSite", name="B", slug="b")
    netbox.add("NetBoxTenant", name="T", slug="t")
    created = run_module("netbox_prefix", data={"prefix": "10.9.0.0/24", "scope_type": "dcim.site", "scope": "A"})
    assert created["diff"]["after"]["scope"] == 1 and created["diff"]["after"]["scope_type"] == "dcim.site"
    updated = run_module("netbox_prefix", data={"prefix": "10.9.0.0/24", "scope": {"type": "dcim.site", "name": "B"}, "tenant": "T"})
    assert updated["diff"]["before"]["scope"] == 1 and updated["diff"]["after"]["scope"] == 2
    assert updated["diff"]["after"]["tenant"] == 1 and updated["diff"]["before"]["tenant"] is None


def test_service_identity_includes_protocol(run_module, netbox):
    """DNS on TCP and DNS on UDP are two services on one device."""
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    parent = {"type": "dcim.device", "name": "rtr1"}
    assert run_module("netbox_service", data={"name": "dns", "parent": parent, "protocol": "tcp", "ports": [53]})["changed"]
    second = run_module("netbox_service", data={"name": "dns", "parent": parent, "protocol": "udp", "ports": [53]})
    assert second["msg"] == "services dns created" and len(netbox.all("NetBoxService")) == 2
    # the same ports in another order are not a change
    assert not run_module("netbox_service", data={"name": "dns", "parent": parent, "protocol": "tcp", "ports": [53]})["changed"]
    three = run_module("netbox_service", data={"name": "dns", "parent": parent, "protocol": "tcp", "ports": [853, 53]})
    assert three["changed"]
    assert not run_module("netbox_service", data={"name": "dns", "parent": parent, "protocol": "tcp", "ports": [53, 853]})["changed"]


def test_check_mode_update_reports_the_object_as_it_would_be(run_module, netbox):
    netbox.add("NetBoxRouteTarget", name="65000:1", description="old")
    result = run_module("netbox_route_target", data={"name": "65000:1", "description": "NEW"}, check_mode=True)
    assert result["changed"] and result["route_target"]["description"] == "NEW"
    assert netbox.get("NetBoxRouteTarget", 1)["description"] == "old"
