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


def test_hosts_and_ansible_host(inventory, netbox):
    seed(netbox)
    data = inventory()
    assert sorted(data.hosts) == ["sw1", "sw2", "vm1"]
    sw1 = data.hosts["sw1"].vars
    assert sw1["ansible_host"] == "10.0.0.1"
    assert sw1["site"] == "fra1"
    assert sw1["site_id"] == 1
    assert sw1["region"] == "germany"
    assert sw1["site_group"] == "colo"
    assert sw1["role"] == "core-switch"
    assert sw1["device_type"] == "c9300"
    assert sw1["manufacturer"] == "cisco"
    assert sw1["platform"] == "ios-xe"
    assert sw1["status"] == "active"
    assert sw1["tag_slugs"] == ["prod"]
    assert sw1["custom_fields"] == {"owner": "alice", "inv_name": "SW-ONE"}
    assert sw1["local_context_data"] == {"snmp": "public"}
    assert sw1["is_virtual"] is False
    assert data.hosts["vm1"].vars["is_virtual"] is True
    assert data.hosts["vm1"].vars["cluster"] == "cl1"
    assert data.hosts["vm1"].vars["cluster_type"] == "vmware"
    assert "config_context" not in sw1


def test_group_by_fields_and_paths(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["site", "role", "device_type.manufacturer", "status", "tags", "is_virtual", "cluster.type"])
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["site_fra1"] == ["sw1", "vm1"]
    assert groups["site_lon1"] == ["sw2"]
    assert groups["role_core_switch"] == ["sw1", "vm1"]
    assert groups["role_network"] == ["sw2"]
    assert groups["manufacturer_cisco"] == ["sw1", "sw2"]
    assert groups["status_active"] == ["sw1", "vm1"]
    assert groups["tags_prod"] == ["sw1", "vm1"]
    assert groups["is_virtual_true"] == ["vm1"]
    assert groups["cluster_type_vmware"] == ["vm1"]


def test_legacy_group_by_names(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["sites", "region", "device_roles", "manufacturers", "site_group"])
    names = set(data.groups)
    assert {"site_fra1", "region_germany", "region_europe", "role_core_switch", "manufacturer_cisco", "site_group_colo"} <= names


def test_region_hierarchy_rolls_up_by_default(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["region"])
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["region_germany"] == ["sw1", "vm1"]
    assert groups["region_europe"] == ["sw1", "sw2", "vm1"]
    assert data.groups["region_germany"] in data.groups["region_europe"].child_groups


def test_role_hierarchy_is_opt_in(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["role"])
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["role_network"] == ["sw2"]
    data = inventory(group_by=["role"], parent_groups=["role"])
    groups = {name: sorted(h.name for h in g.get_hosts()) for name, g in data.groups.items()}
    assert groups["role_network"] == ["sw1", "sw2", "vm1"]
    assert groups["role_core_switch"] == ["sw1", "vm1"]


def test_plurals_and_raw_group_names(inventory, netbox):
    seed(netbox)
    data = inventory(group_by=["site"], plurals=True)
    assert "sites_fra1" in data.groups
    assert data.hosts["sw1"].vars["site"] == ["fra1"]
    assert data.hosts["sw1"].vars["ansible_host"] == "10.0.0.1"
    data = inventory(group_by=["site"], group_names_raw=True)
    assert "fra1" in data.groups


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
    assert data.hosts["sw1"].vars["config_context"] == {"ntp": ["a"]}
    data = inventory(config_context=True, flatten_config_context=True, flatten_custom_fields=True,
                     flatten_local_context_data=True)
    assert data.hosts["sw1"].vars["ntp"] == ["a"]
    assert data.hosts["sw1"].vars["owner"] == "alice"
    assert data.hosts["sw1"].vars["snmp"] == "public"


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
        assert sorted(h.name for h in data.groups["services_ssh"].get_hosts()) == ["sw1"]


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
    assert data.hosts["stack1"].vars["id"] == 3


def test_site_data_and_prefixes(inventory, netbox):
    seed(netbox)
    netbox.add("NetBoxPrefix", prefix="10.1.0.0/16", scope_type="dcim.site", scope_id=1)
    data = inventory(prefixes=True, virtual_machines=False)
    site = data.hosts["sw1"].vars["site"]
    assert site["slug"] == "fra1"
    assert [p["prefix"] for p in site["prefixes"]] == ["10.1.0.0/16"]
    assert data.hosts["sw2"].vars["site"]["prefixes"] == []


def test_compose_and_keyed_groups(inventory, netbox):
    seed(netbox)
    data = inventory(compose={"ansible_network_os": "platform"},
                     keyed_groups=[{"key": "tenant", "prefix": "tenant"}])
    assert data.hosts["sw1"].vars["ansible_network_os"] == "ios-xe"


def test_rename_variables(inventory, netbox):
    seed(netbox)
    data = inventory(rename_variables=[{"pattern": "^site$", "repl": "netbox_site"}])
    assert data.hosts["sw1"].vars["netbox_site"] == "fra1"
    assert "site" not in data.hosts["sw1"].vars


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
