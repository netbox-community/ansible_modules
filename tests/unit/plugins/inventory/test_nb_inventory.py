# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import functools

import pytest
import yaml

from ansible.errors import AnsibleParserError
from ansible.inventory.data import InventoryData
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import inventory_loader

from ansible_collections.netbox.netbox.plugins.module_utils import netbox_client
from ansible_collections.netbox.netbox.plugins.inventory import nb_inventory


@pytest.fixture
def inventory(monkeypatch, netbox, tmp_path):
    monkeypatch.setattr(
        nb_inventory, "NetBoxClient",
        functools.partial(netbox_client.NetBoxClient, transport=netbox.transport),
    )
    # Group names honour the user's force_valid_group_names setting, as in 3.x; these tests assume `always`.
    import ansible.constants
    monkeypatch.setattr(ansible.constants, "TRANSFORM_INVALID_GROUP_CHARS", "always")

    def build(**config):
        config.setdefault("plugin", "netbox.netbox.nb_inventory")
        config.setdefault("api_endpoint", netbox.base_url)
        config.setdefault("token", "secret")
        path = tmp_path / "netbox_inventory.yml"
        path.write_text(yaml.safe_dump(config))
        plugin = inventory_loader.get("netbox.netbox.nb_inventory")
        data = InventoryData()
        assert plugin.verify_file(str(path))
        plugin.parse(data, DataLoader(), str(path), cache=False)
        return data

    return build


def seed(netbox):
    netbox.add("NetBoxRegion", name="Europe", slug="europe")
    netbox.add("NetBoxRegion", name="Germany", slug="germany", parent=1)
    netbox.add("NetBoxSiteGroup", name="Colo", slug="colo")
    netbox.add("NetBoxTenant", name="Acme", slug="acme")
    netbox.add("NetBoxSite", name="FRA1", slug="fra1", status="active", region=2, group=1, tenant=1, facility="F1",
               time_zone="Europe/Berlin")
    netbox.add("NetBoxSite", name="LON1", slug="lon1", status="active", region=1)
    netbox.add("NetBoxManufacturer", name="Cisco", slug="cisco")
    netbox.add("NetBoxDeviceType", model="C9300", slug="c9300", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="Network", slug="network")
    netbox.add("NetBoxDeviceRole", name="Core Switch", slug="core-switch", parent=1)
    netbox.add("NetBoxPlatform", name="IOS-XE", slug="ios-xe")
    netbox.add("NetBoxTag", name="Prod", slug="prod")
    netbox.add("NetBoxIPAddress", address="10.0.0.1/24", dns_name="sw1.example.com")
    netbox.add("NetBoxIPAddress", address="10.0.0.2/24")
    netbox.add("NetBoxDevice", name="sw1", site=1, device_type=1, role=2, platform=1, status="active",
               primary_ip4=1, primary_ip=1, tags=[1], custom_fields={"owner": "alice", "inv_name": "SW-ONE"},
               local_context_data={"snmp": "public"})
    netbox.add("NetBoxDevice", name="sw2", site=2, device_type=1, role=1, status="planned", primary_ip4=2, primary_ip=2,
               tags=[])
    netbox.add("NetBoxClusterType", name="VMware", slug="vmware")
    netbox.add("NetBoxClusterGroup", name="G", slug="g")
    netbox.add("NetBoxCluster", name="cl1", type=1, group=1)
    netbox.add("NetBoxVirtualMachine", name="vm1", cluster=1, site=1, role=2, status="active", tags=[1])


def test_hosts_and_host_variables_as_3x_set_them(inventory, netbox):
    seed(netbox)
    data = inventory()
    assert sorted(data.hosts) == ["sw1", "sw2", "vm1"]
    sw1 = data.hosts["sw1"].vars
    assert sw1["ansible_host"] == "10.0.0.1" and sw1["primary_ip4"] == "10.0.0.1"
    # plurals is on by default, as in 3.x: one-element lists under plural names
    assert sw1["sites"] == ["fra1"] and sw1["device_roles"] == ["core-switch"]
    assert sw1["device_types"] == ["c9300"] and sw1["manufacturers"] == ["cisco"] and sw1["platforms"] == ["ios-xe"]
    assert sw1["regions"] == ["germany", "europe"] and sw1["site_groups"] == ["colo"]
    assert sw1["status"] == {"value": "active", "label": "Active"}
    assert sw1["tags"] == ["prod"]
    assert sw1["custom_fields"] == {"owner": "alice", "inv_name": "SW-ONE"}
    assert sw1["local_context_data"] == [{"snmp": "public"}]
    assert "facility" not in sw1 and "time_zone" not in sw1  # only when grouped by, as in 3.x
    sw1 = inventory(group_by=["facility", "time_zone", "utc_offset"]).hosts["sw1"].vars
    assert sw1["facility"] == "F1" and sw1["time_zone"] == "Europe_Berlin" and sw1["utc_offset"].startswith("plus_")
    assert sw1["is_virtual"] is False and sw1["services"] == []
    assert "config_context" not in sw1 and "tenants" not in sw1
    vm1 = data.hosts["vm1"].vars
    assert vm1["is_virtual"] is True and vm1["cluster"] == "cl1" and vm1["cluster_type"] == "vmware" and vm1["cluster_group"] == "g"


def test_singular_shapes_without_plurals(inventory, netbox):
    seed(netbox)
    sw1 = inventory(plurals=False).hosts["sw1"].vars
    assert sw1["site"] == "fra1" and sw1["role"] == "core-switch" and sw1["manufacturer"] == "cisco"
    assert sw1["local_context_data"] == {"snmp": "public"}
    assert sw1["regions"] == ["germany", "europe"]  # hierarchies are always lists


def test_group_by_as_3x_named_groups(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["sites", "device_roles", "manufacturers", "status", "tags", "is_virtual", "cluster_type", "region"])
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["sites_fra1"] == ["sw1", "vm1"] and groups["sites_lon1"] == ["sw2"]
    assert groups["device_roles_core_switch"] == ["sw1", "vm1"] and groups["device_roles_network"] == ["sw2"]
    assert groups["manufacturers_cisco"] == ["sw1", "sw2"]
    assert groups["status_active"] == ["sw1", "vm1"]
    assert groups["tags_prod"] == ["sw1", "vm1"]
    assert groups["is_virtual"] == ["vm1"] and "is_virtual_false" not in groups
    assert groups["cluster_type_vmware"] == ["vm1"]
    # region groups hold site groups, which hold the hosts
    assert data.groups["sites_fra1"] in data.groups["region_germany"].child_groups
    assert data.groups["region_germany"] in data.groups["region_europe"].child_groups
    assert groups["region_europe"] == ["sw1", "sw2", "vm1"]


def test_singular_group_names_without_plurals(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["site", "role", "manufacturer"], plurals=False)
    assert {"site_fra1", "role_core_switch", "manufacturer_cisco"} <= set(data.groups)
    data = inventory(group_by=["site"], plurals=False, group_names_raw=True)
    assert "fra1" in data.groups


def test_group_by_paths_are_an_extension(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["device_type.manufacturer", "cluster.type", "role"], plurals=False)
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["device_type_manufacturer_cisco"] == ["sw1", "sw2"]
    assert groups["cluster_type_vmware"] == ["vm1"]
    assert groups["role_network"] == ["sw2"]
    data = inventory(group_by=["role"], parent_groups=["role"], plurals=False)
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["role_network"] == ["sw1", "sw2", "vm1"] and groups["role_core_switch"] == ["sw1", "vm1"]


def test_unknown_group_by_fails(inventory, netbox):
    seed(netbox)
    with pytest.raises(AnsibleParserError) as exc:
        inventory(group_by=["colour"])
    assert "colour" in str(exc.value)


def test_query_filters(inventory, netbox):
    seed(netbox)
    data = inventory(query_filters=[{"status": "active"}], device_query_filters=["site=lon1"])
    assert sorted(data.hosts) == ["vm1"]
    data = inventory(device_query_filters=[{"site": "fra1,lon1"}], virtual_machines=False)
    assert sorted(data.hosts) == ["sw1", "sw2"]


def test_unknown_filter_warns_or_fails(inventory, netbox):
    seed(netbox)
    data = inventory(query_filters=[{"sitee": "fra1"}])
    assert sorted(data.hosts) == ["sw1", "sw2", "vm1"]
    with pytest.raises(AnsibleParserError) as exc:
        inventory(query_filters=[{"sitee": "fra1"}], strict=True)
    assert "sitee" in str(exc.value)


def test_config_context_excluded_unless_asked(inventory, netbox):
    seed(netbox)
    inventory()
    device_requests = [r for r in netbox.requests if r.path.endswith("/dcim/devices/")]
    assert all(r.query.get("exclude") == ["config_context"] for r in device_requests)
    netbox.requests[:] = []
    netbox.get("NetBoxDevice", 1)["config_context"] = {"ntp": ["a"]}
    data = inventory(config_context=True)
    assert data.hosts["sw1"].vars["config_context"] == [{"ntp": ["a"]}]  # wrapped, with plurals on
    assert inventory(config_context=True, plurals=False).hosts["sw1"].vars["config_context"] == {"ntp": ["a"]}
    data = inventory(config_context=True, flatten_config_context=True, flatten_custom_fields=True,
                     flatten_local_context_data=True)
    assert data.hosts["sw1"].vars["ntp"] == ["a"]
    assert data.hosts["sw1"].vars["owner"] == "alice"
    assert data.hosts["sw1"].vars["snmp"] == "public"


def test_trust_templates(inventory, netbox):
    # From ansible-core 2.19, inventory data is only rendered as a template when the plugin marks it; before
    # 2.19 everything is, and the option is a no-op.
    import ansible.template
    if not hasattr(ansible.template, "trust_as_template"):
        pytest.skip("ansible-core before 2.19 renders every inventory value")
    is_trusted_as_template = ansible.template.is_trusted_as_template
    seed(netbox)
    netbox.get("NetBoxDevice", 1)["config_context"] = {"greeting": "hello {{ inventory_hostname }}", "ntp": ["{{ a }}"]}
    plain = inventory(config_context=True).hosts["sw1"].vars
    assert not is_trusted_as_template(plain["config_context"][0]["greeting"])
    trusted = inventory(config_context=True, trust_templates=True).hosts["sw1"].vars
    assert is_trusted_as_template(trusted["config_context"][0]["greeting"])
    assert is_trusted_as_template(trusted["config_context"][0]["ntp"][0])
    assert is_trusted_as_template(trusted["custom_fields"]["owner"])
    assert trusted["is_virtual"] is False


def test_hostname_field_and_dns_name(inventory, netbox):
    seed(netbox)
    data = inventory(hostname_field="inv_name", dns_name=True, ansible_host_dns_name=True)
    assert "SW-ONE" in data.hosts
    assert data.hosts["SW-ONE"].vars["dns_name"] == "sw1.example.com"
    assert data.hosts["SW-ONE"].vars["ansible_host"] == "sw1.example.com"
    assert data.hosts["sw2"].vars["ansible_host"] == "10.0.0.2"


def test_interfaces_and_services(inventory, netbox):
    seed(netbox)
    netbox.add("NetBoxInterface", name="Gi1", device=1, type="1000base-t")
    netbox.add("NetBoxInterface", name="Gi1", device=2, type="1000base-t")
    netbox.add("NetBoxIPAddress", address="192.0.2.1/24", assigned_object_type="dcim.interface", assigned_object_id=1)
    netbox.add("NetBoxService", name="ssh", ports=[22], protocol="tcp", parent_object_type="dcim.device", parent_object_id=1)
    for fetch_all in (True, False):
        data = inventory(interfaces=True, services=True, fetch_all=fetch_all, group_by=["services"])
        sw1 = data.hosts["sw1"].vars
        assert [i["name"] for i in sw1["interfaces"]] == ["Gi1"]
        assert sw1["interfaces"][0]["ip_addresses"][0]["address"] == "192.0.2.1/24"
        assert [s["name"] for s in sw1["services"]] == ["ssh"]
        assert data.hosts["sw2"].vars["services"] == []
        assert sorted(h.name for h in data.groups["service_ssh"].get_hosts()) == ["sw1"]  # 3.x: service_<name>


def test_batched_requests_respect_uri_length(inventory, netbox):
    seed(netbox)
    for i in range(30):
        netbox.add("NetBoxDevice", name="d%d" % i, site=1, device_type=1, role=1)
    inventory(interfaces=True, fetch_all=False, max_uri_length=120, virtual_machines=False)
    interface_requests = [r for r in netbox.requests if r.path.endswith("/dcim/interfaces/")]
    assert len(interface_requests) > 1
    assert all(len(r.url) <= 120 + len(netbox.base_url) + 40 for r in interface_requests)


def test_concurrent_pagination(inventory, netbox):
    seed(netbox)
    for i in range(10):
        netbox.add("NetBoxDevice", name="d%d" % i, site=1, device_type=1, role=1)
    data = inventory(page_size=3, threads=3, virtual_machines=False)
    assert len(data.hosts) == 12
    pages = [r for r in netbox.requests if r.path.endswith("/dcim/devices/")]
    assert len(pages) == 4
    assert sorted(int(r.query.get("offset", ["0"])[0]) for r in pages) == [0, 3, 6, 9]


def test_virtual_chassis_name(inventory, netbox):
    seed(netbox)
    netbox.add("NetBoxVirtualChassis", name="stack1", master=3)
    netbox.add("NetBoxDevice", name="stack1-1", site=1, device_type=1, role=1, virtual_chassis=1, vc_position=1)
    netbox.add("NetBoxDevice", name="stack1-2", site=1, device_type=1, role=1, virtual_chassis=1, vc_position=2)
    data = inventory(virtual_chassis_name=True, virtual_machines=False)
    assert "stack1" in data.hosts
    assert "stack1-1" not in data.hosts and "stack1-2" not in data.hosts
    # Without the option, the chassis is one host named after its master; the other members are not hosts (as in 3.x).
    data = inventory(virtual_machines=False)
    assert "stack1-1" in data.hosts and "stack1-2" not in data.hosts


def test_site_data_and_prefixes(inventory, netbox):
    seed(netbox)
    netbox.add("NetBoxPrefix", prefix="10.1.0.0/16", scope_type="dcim.site", scope_id=1)
    data = inventory(prefixes=True, virtual_machines=False, plurals=False)
    site = data.hosts["sw1"].vars["site"]
    assert site["slug"] == "fra1"
    assert [p["prefix"] for p in site["prefixes"]] == ["10.1.0.0/16"]
    assert data.hosts["sw2"].vars["site"]["prefixes"] == []


def test_compose_and_keyed_groups(inventory, netbox):
    seed(netbox)
    # compose, groups and keyed_groups read the object as NetBox returns it, as in 3.x
    data = inventory(compose={"ansible_network_os": "platform.slug", "rack_id": "rack.id"},
                     keyed_groups=[{"key": "site.slug", "prefix": "by_site"}],
                     groups={"switches": "name.startswith('sw')"})
    assert data.hosts["sw1"].vars["ansible_network_os"] == "ios-xe"
    assert sorted(h.name for h in data.groups["by_site_fra1"].get_hosts()) == ["sw1", "vm1"]
    assert sorted(h.name for h in data.groups["switches"].get_hosts()) == ["sw1", "sw2"]


def test_rename_variables(inventory, netbox):
    seed(netbox)
    data = inventory(rename_variables=[{"pattern": "^sites$", "repl": "netbox_sites"}])
    assert data.hosts["sw1"].vars["netbox_sites"] == ["fra1"]
    assert "sites" not in data.hosts["sw1"].vars


def test_bad_group_by_path(inventory, netbox):
    seed(netbox)
    with pytest.raises(AnsibleParserError) as exc:
        inventory(group_by=["site.colour"])
    assert "colour" in str(exc.value)


def test_path_prefixed_netbox(inventory, netbox):
    seed(netbox)
    netbox.prefix = "/netbox"
    data = inventory(api_endpoint=netbox.base_url + "/netbox")
    assert "sw1" in data.hosts
