# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
`data` is a dict option, and Ansible takes a dict option as a mapping or as
text: a JSON string, or key=value pairs. 3.x accepted every form, because it
read only what Ansible had converted. A task must do the same thing whichever
form `data` is in.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json

import pytest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

try:
    from ansible.template import trust_as_template
except ImportError:
    # ansible-core before 2.19 renders any string that holds a template.
    def trust_as_template(value):
        return value

# ansible-core 2.16's filters import the standard library's crypt, which Python 3.12 deprecates.
pytestmark = pytest.mark.filterwarnings("ignore:'crypt' is deprecated:DeprecationWarning")


def templated(expression, **variables):
    """What Ansible hands a module for a templated argument."""
    return Templar(loader=DataLoader(), variables=variables).template(trust_as_template(expression))


def key_value(data):
    return " ".join("%s='%s'" % item for item in data.items())


FORMS = {
    "a mapping in the task": dict,
    "a variable holding a mapping": lambda data: templated("{{ d }}", d=data),
    "a JSON string": json.dumps,
    "to_json of a mapping": lambda data: templated("{{ d | to_json }}", d=data),
    "key=value text": key_value,
}
# key=value text has no way to say null.
FORMS_WITH_NULL = [name for name in FORMS if name != "key=value text"]

SITE = {"name": "DC 1", "slug": "dc-1", "status": "active", "description": "first"}


def start_over(netbox):
    """The fake NetBox as it was before anything ran, so two runs can be compared."""
    netbox.objects.clear()
    netbox.next_id.clear()
    del netbox.requests[:]


def sent(netbox):
    """Every write the fake received, as (method, path, body)."""
    return [(r.method, r.path, r.body) for r in netbox.requests if r.method != "GET"]


def test_text_forms_are_what_ansible_hands_a_module():
    assert FORMS["a variable holding a mapping"](SITE) == SITE
    assert isinstance(FORMS["a JSON string"](SITE), str)
    assert isinstance(FORMS["to_json of a mapping"](SITE), str)
    assert json.loads(FORMS["to_json of a mapping"](SITE)) == SITE
    assert FORMS["key=value text"](SITE) == "name='DC 1' slug='dc-1' status='active' description='first'"


@pytest.mark.parametrize("form", sorted(FORMS))
def test_create_is_the_same_in_every_form(run_module, netbox, form):
    as_mapping = run_module("netbox_site", data=dict(SITE), diff=True)
    writes_as_mapping, stored_as_mapping = sent(netbox), netbox.get("NetBoxSite", 1)
    start_over(netbox)

    result = run_module("netbox_site", data=FORMS[form](SITE), diff=True)
    assert result["changed"]
    assert result == as_mapping
    assert sent(netbox) == writes_as_mapping
    assert netbox.get("NetBoxSite", 1) == stored_as_mapping


@pytest.mark.parametrize("form", sorted(FORMS))
def test_rerun_in_another_form_changes_nothing(run_module, netbox, form):
    run_module("netbox_site", data=dict(SITE))
    again = run_module("netbox_site", data=FORMS[form](SITE))
    assert not again["changed"]
    assert again == run_module("netbox_site", data=dict(SITE))


@pytest.mark.parametrize("form", sorted(FORMS))
def test_update_is_the_same_in_every_form(run_module, netbox, form):
    change = {"name": "DC 1", "description": "second", "status": "planned"}

    def seed():
        start_over(netbox)
        netbox.add("NetBoxSite", name="DC 1", slug="dc-1", status="active", description="first")
        del netbox.requests[:]

    seed()
    as_mapping = run_module("netbox_site", data=dict(change), diff=True)
    writes_as_mapping = sent(netbox)
    seed()
    result = run_module("netbox_site", data=FORMS[form](change), diff=True)
    assert result["changed"]
    assert result == as_mapping
    assert sent(netbox) == writes_as_mapping
    assert netbox.get("NetBoxSite", 1)["description"] == "second"


@pytest.mark.parametrize("form", FORMS_WITH_NULL)
def test_null_clears_in_every_form_that_can_say_it(run_module, netbox, form):
    clear = {"name": "DC 1", "tenant": None}

    def seed():
        start_over(netbox)
        netbox.add("NetBoxTenant", name="Acme", slug="acme")
        netbox.add("NetBoxSite", name="DC 1", slug="dc-1", status="active", tenant=1)
        del netbox.requests[:]

    seed()
    as_mapping = run_module("netbox_site", data=dict(clear), diff=True)
    writes_as_mapping = sent(netbox)
    assert as_mapping["changed"] and netbox.get("NetBoxSite", 1)["tenant"] is None
    seed()
    result = run_module("netbox_site", data=FORMS[form](clear), diff=True)
    assert result == as_mapping
    assert sent(netbox) == writes_as_mapping
    assert netbox.get("NetBoxSite", 1)["tenant"] is None


def test_text_that_is_not_a_mapping_is_refused_by_ansible(run_module):
    with pytest.raises(run_module.failed) as exc:
        run_module("netbox_site", data="DC 1")
    assert "dict" in exc.value.result["msg"]
