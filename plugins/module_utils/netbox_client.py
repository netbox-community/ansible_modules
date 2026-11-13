# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
A small NetBox REST client over ansible.module_utils.urls.

It depends on nothing outside ansible-core, so the collection needs no Python
packages installed on the controller or in an execution environment. The
transport is a callable, so tests can replace it with a fake.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import re
import uuid

from ansible.module_utils.six.moves.urllib.parse import urlencode
from ansible.module_utils.six.moves.urllib.error import HTTPError, URLError
from ansible.module_utils.common.text.converters import to_text, to_bytes, to_native
from ansible.module_utils.urls import open_url


class NetBoxError(Exception):
    """A request NetBox refused, or could not be made."""

    def __init__(self, message, status=None, body=None, url=None):
        super(NetBoxError, self).__init__(message)
        self.status = status
        self.body = body
        self.url = url


def parse_version(raw):
    """
    The version NetBox reports, as a tuple of integers.

    netbox-docker reports strings such as '4.2.9-Docker-3.2.1', and a
    development checkout '4.3.0-dev'; only the leading dotted integers count.
    """
    match = re.match(r"^\s*v?(\d+(?:\.\d+)*)", to_text(raw or ""))
    if not match:
        raise ValueError("cannot read a NetBox version from %r" % (raw,))
    return tuple(int(part) for part in match.group(1).split("."))


def version_string(version):
    return ".".join(str(part) for part in version)


def flatten_errors(body, prefix=""):
    """NetBox's validation errors, {field: [messages]}, as one line each."""
    lines = []
    if isinstance(body, dict):
        for key, value in body.items():
            path = "%s.%s" % (prefix, key) if prefix else str(key)
            lines.extend(flatten_errors(value, path))
    elif isinstance(body, list):
        for item in body:
            if isinstance(item, (dict, list)):
                lines.extend(flatten_errors(item, prefix))
            else:
                lines.append("%s: %s" % (prefix, item) if prefix else str(item))
    elif body is not None:
        lines.append("%s: %s" % (prefix, body) if prefix else str(body))
    return lines


def urllib_transport(url, method, headers, data, timeout, validate_certs, client_cert, client_key, ca_path, follow_redirects):
    """The default transport: ansible.module_utils.urls.open_url."""
    try:
        response = open_url(
            url,
            method=method,
            headers=headers,
            data=data,
            timeout=timeout,
            validate_certs=validate_certs,
            client_cert=client_cert,
            client_key=client_key,
            ca_path=ca_path,
            follow_redirects=follow_redirects,
            # A ~/.netrc entry for the host would otherwise replace the token.
            use_netrc=False,
        )
    except HTTPError as exc:
        return exc.code, exc.read()
    except URLError as exc:
        raise NetBoxError("cannot reach NetBox at %s: %s" % (url, to_native(exc.reason)), url=url)
    except Exception as exc:  # pylint: disable=broad-except
        raise NetBoxError("request to %s failed: %s" % (url, to_native(exc)), url=url)
    return response.getcode(), response.read()


class NetBoxClient(object):
    """
    Talks to one NetBox. Paths are relative to /api/, as the IR records them
    (dcim/sites), and bodies are JSON unless a file is attached.
    """

    def __init__(self, url, token=None, validate_certs=True, client_cert=None, client_key=None, ca_path=None,
                 headers=None, timeout=60, transport=urllib_transport, user_agent=None, follow_redirects="safe"):
        self.base_url = (url or "").rstrip("/")
        if not self.base_url:
            raise NetBoxError("netbox_url is required: set it, or the NETBOX_API environment variable")
        self.api_url = self.base_url + "/api/"
        self.headers = {"Accept": "application/json"}
        if user_agent:
            self.headers["User-Agent"] = user_agent
        if token:
            if isinstance(token, dict):
                self.headers["Authorization"] = "%s %s" % (
                    str(token.get("type", "Token")).capitalize(), token.get("value"))
            else:
                self.headers["Authorization"] = "Token %s" % token
        if isinstance(headers, str):
            headers = json.loads(headers)
        self.headers.update(headers or {})
        self.validate_certs = validate_certs
        self.client_cert = client_cert
        self.client_key = client_key
        self.ca_path = ca_path
        self.timeout = timeout
        self.transport = transport
        self.follow_redirects = follow_redirects
        self._version = None

    # -- transport --------------------------------------------------------

    def url_for(self, path, params=None):
        url = self.api_url + path.strip("/") + "/"
        if params:
            pairs = []
            for key, value in sorted(params.items()):
                if isinstance(value, (list, tuple, set)):
                    for item in sorted(value, key=str):
                        pairs.append((key, _query_value(item)))
                else:
                    pairs.append((key, _query_value(value)))
            url += "?" + urlencode(pairs)
        return url

    def request(self, method, path, params=None, body=None, files=None, absolute_url=None, raw=False):
        """
        One request; the status and the parsed JSON body (text where it is
        not JSON; the bytes themselves when raw is set, as for a stored file).
        """
        url = absolute_url or self.url_for(path, params)
        headers = dict(self.headers)
        data = None
        if files:
            data, content_type = _multipart(body or {}, files)
            headers["Content-Type"] = content_type
        elif body is not None:
            data = to_bytes(json.dumps(body))
            headers["Content-Type"] = "application/json"
        status, raw_body = self.transport(
            url, method, headers, data, self.timeout, self.validate_certs,
            self.client_cert, self.client_key, self.ca_path, self.follow_redirects,
        )
        if raw and status < 400:
            return status, raw_body or b""
        text = to_text(raw_body or b"", errors="surrogate_or_strict")
        parsed = None
        if text:
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = text
        if status >= 400:
            if status in (401, 403):
                detail = "NetBox refused the token (HTTP %d)" % status
            elif status == 404 and not isinstance(parsed, dict):
                detail = "HTTP 404 for %s: is netbox_url the NetBox root (without /api)?" % url
            else:
                detail = "; ".join(flatten_errors(parsed)) or ("HTTP %d" % status)
            raise NetBoxError("%s %s: %s" % (method, url, detail), status=status, body=parsed, url=url)
        return status, parsed

    # -- the API ----------------------------------------------------------

    def status(self):
        return self.request("GET", "status")[1]

    @property
    def version(self):
        if self._version is None:
            status = self.status()
            try:
                self._version = parse_version((status or {}).get("netbox-version"))
            except ValueError as exc:
                raise NetBoxError("%s: is %s a NetBox?" % (to_native(exc), self.base_url), url=self.api_url)
        return self._version

    def get(self, path, object_id):
        return self.request("GET", "%s/%s" % (path, object_id))[1]

    def list(self, path, params=None, limit=None, max_results=None):
        """Every object the list endpoint answers with, following pagination."""
        params = dict(params or {})
        if limit:
            params["limit"] = limit
        results = []
        url = self.url_for(path, params)
        while url:
            page = self.request("GET", path, absolute_url=url)[1]
            if isinstance(page, dict) and "results" in page:
                results.extend(page["results"])
                url = page.get("next")
                if url and self.base_url and not url.startswith(self.base_url):
                    # NetBox builds `next` from the Host header, which a proxy
                    # may rewrite; keep talking to the address we were given.
                    url = self.base_url + url[url.index("/api/"):]
            elif isinstance(page, list):
                results.extend(page)
                url = None
            else:
                url = None
            if max_results and len(results) >= max_results:
                break
        return results

    def count(self, path, params=None):
        params = dict(params or {})
        params["limit"] = 1
        params["brief"] = 1
        page = self.request("GET", path, params)[1]
        if isinstance(page, dict):
            return page.get("count", len(page.get("results") or []))
        return len(page or [])

    def create(self, path, payload, files=None):
        return self.request("POST", path, body=payload, files=files)[1]

    def update(self, path, object_id, payload, files=None):
        return self.request("PATCH", "%s/%s" % (path, object_id), body=payload, files=files)[1]

    def delete(self, path, object_id):
        return self.request("DELETE", "%s/%s" % (path, object_id))[1]

    def post(self, path, payload):
        """POST to an action endpoint, such as available-ips."""
        return self.request("POST", path, body=payload)[1]


def _query_value(value):
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    return to_text(value)


def _multipart(fields, files):
    """A multipart/form-data body for an upload: JSON fields, then files."""
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value)
        parts.append(to_bytes("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, key, value)))
    for key, (filename, content) in files.items():
        parts.append(to_bytes(
            "--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n" % (boundary, key, filename)))
        parts.append(content)
        parts.append(b"\r\n")
    parts.append(to_bytes("--%s--\r\n" % boundary))
    return b"".join(parts), "multipart/form-data; boundary=%s" % boundary
