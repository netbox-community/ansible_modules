# -*- coding: utf-8 -*-
# Copyright: (c) 2026, NetBox Labs
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type


class ModuleDocFragment(object):
    DOCUMENTATION = r"""
options:
  netbox_url:
    description:
      - The URL of the NetBox instance, including any path prefix it is served under.
      - Falls back to the E(NETBOX_API) and E(NETBOX_URL) environment variables.
    type: str
    required: false
  netbox_token:
    description:
      - An API token for NetBox.
      - Falls back to the E(NETBOX_TOKEN) and E(NETBOX_API_TOKEN) environment variables.
    type: str
    required: false
  validate_certs:
    description:
      - Whether to verify the NetBox server's TLS certificate.
    type: bool
    default: true
  cert:
    description:
      - Path to a client certificate (PEM) to present to NetBox.
    type: path
    required: false
  key:
    description:
      - Path to the private key for O(cert), if it is in a separate file.
    type: path
    required: false
  ca_path:
    description:
      - Path to a CA certificate bundle to verify NetBox's certificate against.
    type: path
    required: false
  headers:
    description:
      - Extra HTTP headers to send with every request, such as those a proxy in front of NetBox requires.
    type: dict
    required: false
  timeout:
    description:
      - Seconds to wait for each request to NetBox.
      - Read from the E(NETBOX_TIMEOUT) environment variable when not given.
    type: int
    default: 60
"""
