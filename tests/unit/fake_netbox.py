# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
An in-memory NetBox, enough of its REST API for the modules and plugins to
run against: list with filters and pagination, retrieve, create, update,
delete, status, and available-ips/prefixes/vlans/asns allocation.

It renders responses the way NetBox does, from the registry: references as
nested objects with id/name/slug/display, choices as value/label, so the
runtime's comparison logic is exercised for real. It is a transport for
NetBoxClient, and is used by every unit test that needs a server.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import ipaddress
import json

try:
    from urllib.parse import parse_qs, urlparse
except ImportError:  # pragma: no cover
    from urlparse import parse_qs, urlparse

from ansible_collections.netbox.netbox.plugins.module_utils.netbox_registry import REGISTRY


# Fields NetBox renders as a choice although the data model has them as plain
# strings, because their choices come from a registry (data source backends).
REGISTRY_CHOICES = {("NetBoxDataSource", "type")}


class Request(object):
    def __init__(self, method, url, headers, data):
        self.method = method
        self.url = url
        self.headers = headers
        self.data = data
        parsed = urlparse(url)
        self.path = parsed.path
        self.query = dict(parse_qs(parsed.query, keep_blank_values=True))
        self.body = None
        self.files = {}  # field -> (filename, bytes), from a multipart upload
        content_type = headers.get("Content-Type", "")
        if data and content_type.startswith("application/json"):
            self.body = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
        elif data and content_type.startswith("multipart/form-data"):
            self.body = {}
            boundary = content_type.split("boundary=", 1)[1].encode("utf-8")
            for part in data.split(b"--" + boundary)[1:]:
                if part.strip() in (b"", b"--"):
                    continue
                head, _sep, value = part.lstrip(b"\r\n").partition(b"\r\n\r\n")
                value = value[:-2] if value.endswith(b"\r\n") else value
                disposition = head.decode("utf-8").split("\r\n")[0]
                name = disposition.split('name="', 1)[1].split('"', 1)[0]
                if 'filename="' in disposition:
                    filename = disposition.split('filename="', 1)[1].split('"', 1)[0]
                    self.files[name] = (filename, value)
                else:
                    text = value.decode("utf-8")
                    self.body[name] = int(text) if text.isdigit() else text

    def __repr__(self):
        return "%s %s" % (self.method, self.url)


class FakeNetBox(object):
    def __init__(self, version="4.7.5", base_url="https://netbox.example.com", page_size=50, prefix=""):
        self.version = version
        self.base_url = base_url
        self.prefix = prefix  # a path NetBox is served under, such as /netbox
        self.page_size = page_size
        self.objects = {}  # endpoint path -> {id: object as stored}
        self.next_id = {}
        self.requests = []
        self.fail_next = None  # a (status, body) pair to answer the next request with
        self.media = {}  # /media/... path -> bytes, as uploads are stored
        self.by_endpoint = {m["endpoint"]: name for name, m in REGISTRY["models"].items() if m["endpoint"]}

    # -- seeding ---------------------------------------------------------

    def add(self, model_name, **fields):
        """Store an object, with references given as IDs or as nested dicts."""
        model = REGISTRY["models"][model_name]
        store = self.objects.setdefault(model["endpoint"], {})
        object_id = fields.pop("id", None) or self.next_id.get(model["endpoint"], 0) + 1
        self.next_id[model["endpoint"]] = max(object_id, self.next_id.get(model["endpoint"], 0))
        stored = {"id": object_id}
        for key, value in fields.items():
            stored[key] = value
        store[object_id] = stored
        return self.render(model_name, stored)

    def get(self, model_name, object_id):
        model = REGISTRY["models"][model_name]
        return self.objects.get(model["endpoint"], {}).get(object_id)

    def all(self, model_name):
        model = REGISTRY["models"][model_name]
        return list(self.objects.get(model["endpoint"], {}).values())

    # -- transport -------------------------------------------------------

    def transport(self, url, method, headers, data, timeout, validate_certs, client_cert, client_key, ca_path,
                  follow_redirects):
        request = Request(method, url, headers, data)
        self.requests.append(request)
        if self.fail_next:
            status = self.fail_next[0]
            body = self.fail_next[1]
            self.fail_next = None
            return status, json.dumps(body).encode("utf-8")
        if headers.get("Authorization") != "Token secret":
            return 403, json.dumps({"detail": "Invalid token"}).encode("utf-8")
        if request.path.startswith(self.prefix + "/media/"):
            content = self.media.get(request.path)
            return (200, content) if content is not None else (404, b"<html>not found</html>")
        status, body = self.dispatch(request)
        return status, json.dumps(body).encode("utf-8") if body is not None else b""

    def dispatch(self, request):
        path = request.path
        api_root = self.prefix + "/api/"
        if not path.startswith(api_root):
            return 404, "<html>not found</html>"
        rel = path[len(api_root):].strip("/")
        if rel == "status":
            return 200, {"netbox-version": self.version, "plugins": {}}
        parts = rel.split("/")
        if len(parts) >= 3 and parts[2].isdigit() and len(parts) == 4 and parts[3].startswith("available-"):
            return self.allocate("/".join(parts[:2]), int(parts[2]), parts[3], request)
        if len(parts) == 2:
            endpoint = rel
            if endpoint not in self.by_endpoint:
                return 404, {"detail": "Not found."}
            if request.method == "GET":
                return self.list(endpoint, request)
            if request.method == "POST":
                return self.create(endpoint, request)
            return 405, {"detail": "Method not allowed."}
        if len(parts) == 3 and parts[2].isdigit():
            endpoint = "/".join(parts[:2])
            object_id = int(parts[2])
            if endpoint not in self.by_endpoint:
                return 404, {"detail": "Not found."}
            store = self.objects.get(endpoint, {})
            if object_id not in store:
                return 404, {"detail": "Not found."}
            if request.method == "GET":
                return 200, self.render(self.by_endpoint[endpoint], store[object_id])
            if request.method in ("PATCH", "PUT"):
                return self.update(endpoint, object_id, request)
            if request.method == "DELETE":
                del store[object_id]
                return 204, None
        return 404, {"detail": "Not found."}

    # -- list --------------------------------------------------------------

    def list(self, endpoint, request):
        model_name = self.by_endpoint[endpoint]
        objects = list(self.objects.get(endpoint, {}).values())
        query = dict(request.query)
        limit = int(query.pop("limit", [str(self.page_size)])[0]) or self.page_size
        offset = int(query.pop("offset", ["0"])[0])
        for name in ("brief", "ordering", "exclude", "fields", "omit"):
            query.pop(name, None)
        matched = [o for o in objects if self.matches(model_name, o, query)]
        page = matched[offset:offset + limit]
        nxt = None
        if offset + limit < len(matched):
            nxt = "%s%s/api/%s/?limit=%d&offset=%d" % (self.base_url, self.prefix, endpoint, limit, offset + limit)
        return 200, {
            "count": len(matched),
            "next": nxt,
            "previous": None,
            "results": [self.render(model_name, o) for o in page],
        }

    def matches(self, model_name, stored, query):
        model = REGISTRY["models"][model_name]
        for key, values in query.items():
            base, _sep, lookup = key.partition("__")
            if base == "q":
                text = json.dumps(stored).lower()
                if not any(v.lower() in text for v in values):
                    return False
                continue
            if base == "virtual_chassis_member_or_master_id":
                # NetBox: the device's interfaces and, if it is a chassis master, its members' too.
                wanted = set()
                for device_id in values:
                    device = self.get("NetBoxDevice", int(device_id))
                    if not device:
                        continue
                    wanted.add(device["id"])
                    chassis = self.get("NetBoxVirtualChassis", device.get("virtual_chassis")) if device.get("virtual_chassis") else None
                    if chassis and chassis.get("master") == device["id"]:
                        wanted.update(d["id"] for d in self.all("NetBoxDevice") if d.get("virtual_chassis") == chassis["id"])
                if stored.get("device") not in wanted:
                    return False
                continue
            if base in ("parent", "within", "within_include"):
                container = ipaddress.ip_network(values[0], strict=False)
                own = stored.get("address") or stored.get("prefix") or stored.get("start_address")
                if not own:
                    return False
                net = ipaddress.ip_network(own, strict=False) if "prefix" in stored else ipaddress.ip_interface(own).network
                inside = net.subnet_of(container) if net.version == container.version else False
                if base == "within" and net == container:
                    inside = False
                if not inside:
                    return False
                continue
            if base.startswith("cf_"):
                if str((stored.get("custom_fields") or {}).get(base[3:])) not in values:
                    return False
                continue
            if base in ("device_id", "virtual_machine_id") and base[:-3] not in model["kinds"]:
                content_type = "dcim.device" if base == "device_id" else "virtualization.virtualmachine"
                if not self.belongs_to(model_name, stored, content_type, [int(v) for v in values]):
                    return False
                continue
            if base == "tag":
                tags = [self.tag_slug(t) for t in stored.get("tags") or []]
                if not any(v in tags for v in values):
                    return False
                continue
            field = self.field_for_filter(model, base)
            if field is None:
                # NetBox ignores query parameters it does not know.
                continue
            kind = model["kinds"].get(field)
            current = stored.get(field)
            if kind in ("ref", "polymorphic") or base.endswith("_id"):
                current_values = self.ref_values(model, field, current, by_id=base.endswith("_id") or lookup == "id")
            elif kind in ("ref_set", "tag_names"):
                current_values = []
                for item in current or []:
                    current_values.extend(self.ref_values(model, field, item, by_id=base.endswith("_id")))
            else:
                current_values = [self.as_filter_text(current)]
            wanted = [v if v != "null" else "None" for v in values]
            if lookup == "n":
                if any(w in current_values for w in wanted):
                    return False
            elif lookup == "empty":
                if (current in (None, "", [])) != (wanted[0] in ("true", "True", "1")):
                    return False
            elif lookup in ("ic", "isw", "iew", "ie", "nic", "nisw", "niew", "nie"):
                text = " ".join(current_values).lower()
                hits = [w.lower() for w in wanted]
                test = {"ic": lambda w: w in text, "isw": text.startswith, "iew": text.endswith, "ie": lambda w: w == text}
                matched = any(test[lookup.lstrip("n")](w) for w in hits)
                if matched == lookup.startswith("n"):
                    return False
            elif not any(w in current_values for w in wanted):
                return False
        return True

    def belongs_to(self, model_name, stored, content_type, ids):
        """Whether a service or IP address hangs off one of the given devices or VMs."""
        if model_name == "NetBoxService":
            return stored.get("parent_object_type") == content_type and stored.get("parent_object_id") in ids
        if model_name == "NetBoxIPAddress":
            owner_type = stored.get("assigned_object_type")
            interface_model = {"dcim.interface": "NetBoxInterface", "virtualization.vminterface": "NetBoxVMInterface"}.get(owner_type)
            if not interface_model:
                return False
            interface = self.get(interface_model, stored.get("assigned_object_id")) or {}
            host_key = "device" if content_type == "dcim.device" else "virtual_machine"
            return interface.get(host_key) in ids
        return False

    def field_for_filter(self, model, name):
        if name in model["kinds"]:
            return name
        if name.endswith("_id") and name[:-3] in model["kinds"]:
            return name[:-3]
        if name == "termination_a_id":
            return "a_terminations"
        return None

    def ref_values(self, model, field, value, by_id):
        """What a reference filter can match: ID, slug, name."""
        if value is None:
            return ["None"]
        target = model["refs"].get(field)
        if isinstance(value, dict):
            nested = value
        elif target and target in REGISTRY["models"]:
            nested = self.get(target, value) or {"id": value}
        else:
            nested = {"id": value}
        out = [str(nested.get("id"))]
        if not by_id:
            for key in ("slug", "name", "model", "address", "prefix", "username", "ssid"):
                if nested.get(key) is not None:
                    out.append(str(nested[key]))
        return out

    def as_filter_text(self, value):
        if value is None:
            return "None"
        if value is True:
            return "true"
        if value is False:
            return "false"
        if isinstance(value, dict):
            return str(value.get("value", value))
        return str(value)

    def tag_slug(self, tag):
        if isinstance(tag, dict):
            return tag.get("slug")
        stored = self.get("NetBoxTag", tag)
        return stored.get("slug") if stored else str(tag)

    # -- write -------------------------------------------------------------

    def create(self, endpoint, request):
        model_name = self.by_endpoint[endpoint]
        model = REGISTRY["models"][model_name]
        body = request.body or {}
        error = self.validate(model, body, creating=True)
        if error:
            return 400, error
        object_id = self.next_id.get(endpoint, 0) + 1
        self.next_id[endpoint] = object_id
        stored = {"id": object_id}
        for key, value in body.items():
            stored[key] = value
        self.store_files(endpoint, stored, request)
        self.objects.setdefault(endpoint, {})[object_id] = stored
        return 201, self.render(model_name, stored)

    def store_files(self, endpoint, stored, request):
        """Uploads are kept under /media/, renamed the way NetBox renames them."""
        for field, (filename, content) in request.files.items():
            object_type = str(stored.get("object_type", "x")).rsplit(".", 1)[-1]
            path = "%s/media/%s/%s_%s_%s" % (self.prefix, endpoint.replace("/", "-"), object_type, stored["id"], filename)
            self.media[path] = content
            stored[field] = self.base_url + path

    def update(self, endpoint, object_id, request):
        model_name = self.by_endpoint[endpoint]
        model = REGISTRY["models"][model_name]
        body = request.body or {}
        error = self.validate(model, body, creating=False)
        if error:
            return 400, error
        stored = self.objects[endpoint][object_id]
        for key, value in body.items():
            if key == "custom_fields" and isinstance(value, dict) and isinstance(stored.get(key), dict):
                stored[key] = dict(stored[key], **value)
            else:
                stored[key] = value
        self.store_files(endpoint, stored, request)
        return 200, self.render(model_name, stored)

    def validate(self, model, body, creating):
        errors = {}
        for key, value in body.items():
            if key not in model["kinds"]:
                continue
            if model["kinds"][key] == "ref" and value is not None:
                target = model["refs"][key]
                if target in REGISTRY["models"] and not self.get(target, value):
                    errors[key] = ["Related object not found using the provided numeric ID: %s" % value]
            if model["kinds"][key] == "enum" and value is not None:
                enum = model["enums"][key]
                if enum["exhaustive"] and value not in enum["values"]:
                    errors[key] = ['"%s" is not a valid choice.' % value]
        return errors or None

    # -- allocation ----------------------------------------------------------

    def allocate(self, endpoint, object_id, action, request):
        source = self.objects.get(endpoint, {}).get(object_id)
        if source is None:
            return 404, {"detail": "Not found."}
        if request.method == "GET":
            return 200, []
        bodies = request.body if isinstance(request.body, list) else [request.body]
        created = []
        if action == "available-ips":
            network = ipaddress.ip_network(source.get("prefix") or source.get("start_address").split("/")[0] + "/24", strict=False)
            taken = {str(ipaddress.ip_interface(o["address"]).ip) for o in self.all("NetBoxIPAddress")}
            hosts = (h for h in network.hosts() if str(h) not in taken)
            for body in bodies:
                try:
                    host = next(hosts)
                except StopIteration:
                    return 409, {"detail": "An insufficient number of IP addresses are available"}
                payload = dict(body)
                payload["address"] = "%s/%s" % (host, payload.pop("prefix_length", None) or network.prefixlen)
                payload.setdefault("vrf", source.get("vrf"))
                created.append(self.create("ipam/ip-addresses", _FakeBody(payload))[1])
        elif action == "available-prefixes":
            parent = ipaddress.ip_network(source["prefix"], strict=False)
            taken = [ipaddress.ip_network(o["prefix"]) for o in self.all("NetBoxPrefix") if o["id"] != object_id]
            for body in bodies:
                length = body["prefix_length"]
                candidate = next((s for s in parent.subnets(new_prefix=length) if not any(s.overlaps(t) for t in taken)), None)
                if candidate is None:
                    return 409, {"detail": "Insufficient space is available to accommodate the requested prefix size(s)"}
                taken.append(candidate)
                payload = dict(body)
                payload.pop("prefix_length")
                payload["prefix"] = str(candidate)
                payload.setdefault("vrf", source.get("vrf"))
                created.append(self.create("ipam/prefixes", _FakeBody(payload))[1])
        elif action == "available-vlans":
            taken = {o["vid"] for o in self.all("NetBoxVLAN") if o.get("group") == object_id}
            for body in bodies:
                vid = next((v for v in range(source.get("vid_ranges", [[1, 4094]])[0][0], 4095) if v not in taken), None)
                if vid is None:
                    return 409, {"detail": "An insufficient number of VLANs are available"}
                taken.add(vid)
                payload = dict(body)
                payload["vid"] = vid
                payload["group"] = object_id
                created.append(self.create("ipam/vlans", _FakeBody(payload))[1])
        elif action == "available-asns":
            taken = {o["asn"] for o in self.all("NetBoxASN")}
            for body in bodies:
                asn = next((a for a in range(source["start"], source["end"] + 1) if a not in taken), None)
                if asn is None:
                    return 409, {"detail": "An insufficient number of ASNs are available"}
                taken.add(asn)
                payload = dict(body)
                payload["asn"] = asn
                payload.setdefault("rir", source.get("rir"))
                created.append(self.create("ipam/asns", _FakeBody(payload))[1])
        else:
            return 404, {"detail": "Not found."}
        return 201, created if isinstance(request.body, list) else created[0]

    # -- rendering -----------------------------------------------------------

    def render(self, model_name, stored):
        """A response for an object, nested the way NetBox nests it."""
        model = REGISTRY["models"][model_name]
        out = {}
        for key, value in stored.items():
            kind = model["kinds"].get(key)
            if kind == "ref":
                out[key] = self.nested(model["refs"][key], value)
            elif kind in ("ref_set", "tag_names"):
                out[key] = [self.nested(model["refs"][key], v) for v in value or []]
            elif kind == "enum" and value is not None:
                enum = model["enums"][key]
                out[key] = {"value": value, "label": enum["labels"].get(str(value), str(value))}
            elif (model_name, key) in REGISTRY_CHOICES and value is not None:
                out[key] = {"value": value, "label": str(value).title()}
            else:
                out[key] = value
        for key, poly in model["poly"].items():
            type_value = stored.get(poly["type_field"])
            id_value = stored.get(poly["id_field"])
            target = REGISTRY["content_types"].get(type_value)
            out[key] = self.nested(target, id_value) if target and id_value else None
        out["url"] = "%s%s/api/%s/%s/" % (self.base_url, self.prefix, model["endpoint"], stored["id"])
        out["display"] = self.display(stored)
        out.setdefault("created", "2026-01-01T00:00:00Z")
        out.setdefault("last_updated", "2026-01-01T00:00:00Z")
        return out

    def nested(self, model_name, value):
        if value is None:
            return None
        if isinstance(value, dict):
            return value
        model = REGISTRY["models"].get(model_name)
        stored = self.get(model_name, value) if model else None
        if stored is None:
            return {"id": value, "display": str(value)}
        out = {"id": stored["id"], "url": "%s%s/api/%s/%s/" % (self.base_url, self.prefix, model["endpoint"], stored["id"]),
               "display": self.display(stored)}
        for key in ("name", "slug", "model", "address", "prefix", "username", "vid", "ssid", "start_address"):
            if key in stored:
                out[key] = stored[key]
        if "manufacturer" in stored and model_name == "NetBoxDeviceType":
            out["manufacturer"] = self.nested("NetBoxManufacturer", stored["manufacturer"])
        if model_name == "NetBoxVirtualChassis":
            # NetBox's brief virtual chassis carries its master.
            out["master"] = self.nested("NetBoxDevice", stored.get("master"))
        return out

    def display(self, stored):
        for key in ("display", "name", "address", "prefix", "model", "username", "ssid"):
            if stored.get(key):
                return str(stored[key])
        return str(stored["id"])


class _FakeBody(object):
    """A request stand-in for an internal create."""

    def __init__(self, body):
        self.body = body
        self.files = {}
