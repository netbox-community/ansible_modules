# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.netbox.netbox.plugins.module_utils.netbox_client import (
    NetBoxClient,
    NetBoxError,
    flatten_errors,
    parse_version,
    version_string,
)
from ansible_collections.netbox.netbox.plugins.module_utils.netbox_values import (
    canonical,
    current_wire,
    equal,
    hex_colon_upper,
    normalise,
    slugify,
)


@pytest.mark.parametrize("raw, expected", [
    ("4.7.5", (4, 7, 5)),
    ("v4.7.5", (4, 7, 5)),
    ("4.7.5-Docker-3.5.0", (4, 7, 5)),
    ("4.2.9-Docker-3.2.1", (4, 2, 9)),
    (" 4.6.0 ", (4, 6, 0)),
    ("4.8", (4, 8)),
])
def test_parse_version(raw, expected):
    assert parse_version(raw) == expected
    assert version_string(parse_version(raw)) == ".".join(str(p) for p in expected)


def test_parse_version_garbage():
    with pytest.raises(ValueError):
        parse_version("unknown")
    with pytest.raises(ValueError):
        parse_version(None)


def test_version_from_a_non_netbox(client, netbox):
    netbox.version = "not-a-version"
    with pytest.raises(NetBoxError) as exc:
        client.version  # pylint: disable=pointless-statement
    assert "NetBox" in str(exc.value)


def test_flatten_errors():
    body = {"name": ["This field is required."], "tags": [{"id": ["Related object not found"]}], "detail": "nope"}
    lines = flatten_errors(body)
    assert "name: This field is required." in lines
    assert any("Related object not found" in line for line in lines)
    assert "detail: nope" in lines


def test_client_requires_url():
    with pytest.raises(NetBoxError):
        NetBoxClient("", "token")


def test_client_url_building(client):
    assert client.url_for("dcim/sites") == "https://netbox.example.com/api/dcim/sites/"
    url = client.url_for("dcim/sites", {"slug": "a", "tag": ["x", "y"], "limit": 0, "has_ip": True, "tenant_id": None})
    assert url.startswith("https://netbox.example.com/api/dcim/sites/?")
    assert "has_ip=true" in url and "tenant_id=null" in url and "tag=x&tag=y" in url


def test_client_token_forms(netbox):
    c = NetBoxClient(netbox.base_url, {"type": "bearer", "value": "abc"}, transport=netbox.transport)
    assert c.headers["Authorization"] == "Bearer abc"
    c = NetBoxClient(netbox.base_url, "abc", transport=netbox.transport, headers='{"X-Test": "1"}')
    assert c.headers["X-Test"] == "1"


def test_client_errors(client, netbox):
    netbox.fail_next = (400, {"slug": ["Enter a valid slug."]})
    with pytest.raises(NetBoxError) as exc:
        client.create("dcim/sites", {"name": "x"})
    assert exc.value.status == 400
    assert "slug: Enter a valid slug." in str(exc.value)
    netbox.fail_next = (403, {"detail": "Invalid token"})
    with pytest.raises(NetBoxError) as exc:
        client.status()
    assert "token" in str(exc.value)


def test_client_count_and_version(client, netbox):
    netbox.add("NetBoxSite", name="A", slug="a")
    netbox.add("NetBoxSite", name="B", slug="b")
    assert client.count("dcim/sites") == 2
    assert client.version == (4, 7, 5)


def test_slugify():
    assert slugify("Data Center 1") == "data-center-1"
    assert slugify("Köln Süd") == "koln-sud"
    assert slugify("  A_B  ") == "a_b"


def test_normalise_and_canonical():
    assert normalise("  Abc ", ["strip", "lowercase"]) == "abc"
    assert normalise("", ["empty_to_null"]) is None
    assert hex_colon_upper("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"
    assert canonical("aa:bb:cc:dd:ee:ff", "macaddress") == "AA:BB:CC:DD:EE:FF"
    assert canonical("2001:DB8::1/64", "ipaddress") == "2001:db8::1/64"
    assert canonical("10.0.0.0/8", "ipnetwork") == "10.0.0.0/8"
    assert canonical("2026-01-01T00:00:00Z", "datetime") == canonical("2026-01-01T00:00:00+00:00", "datetime")
    assert canonical("not a date", "date") == "not a date"


def test_current_wire_and_equal():
    ref = {"kind": "ref"}
    assert current_wire(ref, {"id": 3, "name": "x"}) == 3
    assert equal(ref, 3, 3)
    tags = {"kind": "tag_names"}
    assert equal(tags, [2, 1], current_wire(tags, [{"id": 1}, {"id": 2}]))
    enum = {"kind": "enum"}
    assert current_wire(enum, {"value": "active", "label": "Active"}) == "active"
    cf = {"kind": "json", "api": "custom_fields"}
    assert equal(cf, {"a": 1}, {"a": 1, "b": 2})
    assert not equal(cf, {"a": 2}, {"a": 1, "b": 2})
    addr = {"kind": "string", "format": "ipaddress"}
    assert equal(addr, "2001:DB8::1/64", "2001:db8::1/64")
    fl = {"kind": "float"}
    assert equal(fl, "1.0", 1)
    members = {"kind": "object_list"}
    assert equal(members, [{"object_type": "dcim.interface", "object_id": 1}],
                 current_wire(members, [{"object_type": "dcim.interface", "object_id": 1, "object": {"id": 1}}]))
