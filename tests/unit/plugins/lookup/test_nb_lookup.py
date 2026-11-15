# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import functools

import pytest

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader

from ansible_collections.netbox.netbox.plugins.module_utils import netbox_client
from ansible_collections.netbox.netbox.plugins.plugin_utils import netbox as plugin_utils
from ansible_collections.netbox.netbox.plugins.lookup.nb_lookup import parse_filters


@pytest.fixture
def lookup(monkeypatch, netbox):
    monkeypatch.setattr(
        plugin_utils, "NetBoxClient",
        functools.partial(netbox_client.NetBoxClient, transport=netbox.transport),
    )
    plugin = lookup_loader.get("netbox.netbox.nb_lookup")
    assert plugin is not None

    def run(terms, **kwargs):
        kwargs.setdefault("api_endpoint", netbox.base_url)
        kwargs.setdefault("token", "secret")
        return plugin.run(terms if isinstance(terms, list) else [terms], variables={}, **kwargs)

    return run


def seed(netbox):
    netbox.add("NetBoxSite", name="DC 1", slug="dc-1", status="active")
    netbox.add("NetBoxSite", name="DC 2", slug="dc-2", status="planned")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="Core", slug="core")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxDevice", name="rtr2", site=2, device_type=1, role=1)


def test_parse_filters_text_and_dict():
    assert parse_filters("role=core tag=a tag=b name__ic=rtr") == {"role": "core", "tag": ["a", "b"], "name__ic": "rtr"}
    assert parse_filters({"role": "core"}) == {"role": "core"}
    assert parse_filters(None) == {}


def test_all_devices_key_value(lookup, netbox):
    seed(netbox)
    result = lookup("devices")
    assert [r["key"] for r in result] == [1, 2]
    assert result[0]["value"]["name"] == "rtr1"
    assert result[0]["value"]["site"]["slug"] == "dc-1"


def test_raw_data_and_filters(lookup, netbox):
    seed(netbox)
    result = lookup("devices", api_filter="site=dc-2", raw_data=True)
    assert [r["name"] for r in result] == ["rtr2"]
    result = lookup("devices", api_filter={"site_id": 1}, raw_data=True)
    assert [r["name"] for r in result] == ["rtr1"]


def test_unknown_filter_is_an_error(lookup, netbox):
    seed(netbox)
    with pytest.raises(AnsibleError) as exc:
        lookup("devices", api_filter="sitee=dc-2")
    assert "sitee" in str(exc.value)


def test_filter_lookup_suffix_and_custom_field_allowed(lookup, netbox):
    seed(netbox)
    assert lookup("devices", api_filter="name__ic=rtr", raw_data=True)
    assert lookup("devices", api_filter="cf_owner=x", raw_data=True) == []


def test_term_spellings(lookup, netbox):
    netbox.add("NetBoxIPAddress", address="10.0.0.1/24")
    assert len(lookup("ip-addresses")) == 1
    assert len(lookup("ip_addresses")) == 1
    assert len(lookup("ipam/ip-addresses")) == 1


def test_legacy_terms_still_work_and_are_deprecated(lookup, netbox, monkeypatch):
    """3.x's `interfaces` meant device interfaces; the term is taken, and the caller told to qualify it."""
    from ansible.utils.display import Display
    seen = []
    monkeypatch.setattr(Display, "deprecated", lambda self, msg, **kw: seen.append(msg))
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxManufacturer", name="M", slug="m")
    netbox.add("NetBoxDeviceType", model="T", slug="t", manufacturer=1)
    netbox.add("NetBoxDeviceRole", name="R", slug="r")
    netbox.add("NetBoxDevice", name="rtr1", site=1, device_type=1, role=1)
    netbox.add("NetBoxInterface", name="eth0", device=1, type="1000base-t")
    assert [r["value"]["name"] for r in lookup("interfaces")] == ["eth0"]
    assert seen and "dcim/interfaces" in seen[0]
    assert lookup("virtualization-interfaces") == [] and lookup("virtualization/interfaces") == []
    assert lookup("circuit-providers") == []
    seen[:] = []
    assert [r["value"]["name"] for r in lookup("dcim/interfaces")] == ["eth0"]
    assert not seen


def test_unknown_term(lookup):
    with pytest.raises(AnsibleError) as exc:
        lookup("widgets")
    assert "widgets" in str(exc.value)


def test_id_filter_fetches_one(lookup, netbox):
    seed(netbox)
    result = lookup("devices", api_filter="id=2", raw_data=True)
    assert [r["name"] for r in result] == ["rtr2"]
    assert netbox.requests[-1].path.endswith("/api/dcim/devices/2/")


def test_pagination(lookup, netbox):
    netbox.page_size = 2
    for i in range(5):
        netbox.add("NetBoxTag", name="t%d" % i, slug="t%d" % i)
    assert len(lookup("tags")) == 5
    assert len(lookup("tags", max_results=3)) == 3


def test_plugin_endpoint(lookup, netbox):
    with pytest.raises(AnsibleError) as exc:
        lookup("bgpsession", plugin="netbox_bgp")
    assert "netbox_bgp" in str(exc.value)


def test_bad_token(lookup, netbox):
    with pytest.raises(AnsibleError) as exc:
        lookup("devices", token="wrong")
    assert "token" in str(exc.value)
