===========================
netbox.netbox Release Notes
===========================

.. contents:: Topics

This changelog describes changes after version 3.24.0.

v4.0.0
======

Release Summary
---------------

Version 4.0.0 is a rewrite of the collection. The modules are generated from NetBox's data model for
NetBox 4.6 and 4.7, and share one runtime; the inventory and lookup plugins are new implementations
that need no Python packages beyond ansible-core. Playbooks written for 3.x keep working in most
cases; see docs/migrating-from-3.x.md for what changed.

Major Changes
-------------

- All modules - ``allocate_from`` allocates an IP address, prefix, VLAN or ASN from a parent, idempotently with ``state=present``; it replaces ``state=new`` with ``data.prefix`` and ``first_available``.
- All modules - a field set to ``null`` is cleared where NetBox allows it, and reported where it does not (https://github.com/netbox-community/ansible_modules/issues/330).
- All modules - generated from NetBox's data model, with one runtime. Every object type NetBox's API exposes for writing has a module (132, up from 90). Fields, choices and filters match the connected NetBox version, and a field the version does not have is refused rather than dropped.
- All modules - objects are found by their natural identity (a device by name and site, an IP address by address and VRF), with an ambiguous name narrowed by the task's other references. ``query_params`` remains to override the identity.
- All modules and plugins - no dependency on pynetbox or requests; the collection uses ansible-core's HTTP client.
- nb_inventory - pages are fetched concurrently with a configurable page size; groups can be made from any field or path (``site.region``), following NetBox's hierarchies, including device roles.
- nb_lookup - terms and filters are checked against the data model for the endpoint.

Breaking Changes / Porting Guide
--------------------------------

- NetBox 4.6 or later is required.
- ansible-core 2.16 or later is required.
- nb_inventory - ``plurals`` and ``services`` default to ``false``; ``racks`` is removed; ``follow_redirects`` defaults to ``safe``.
- nb_lookup - ``private_key`` and ``key_file`` are removed; a term present in two apps must be qualified (``dcim/interfaces``).
- netbox_cable - takes ``a_terminations`` and ``b_terminations`` lists, as the NetBox 4 API does, instead of ``termination_a`` and ``termination_b``.
- netbox_device_interface, netbox_device_interface_template, netbox_ipam_role and netbox_user_group are renamed to netbox_interface, netbox_interface_template, netbox_role and netbox_group; the old names redirect.
- netbox_ip_address and netbox_prefix - allocation moves to ``allocate_from``; ``data.prefix`` with ``state=new`` and ``first_available`` are no longer accepted.

Bugfixes
--------

- All modules - NetBox version strings with a suffix (``4.7.5-Docker-3.5.0``) are parsed (https://github.com/netbox-community/ansible_modules/issues/1381).
- All modules - sets of tags and references, custom fields and canonical forms of addresses compare correctly, so re-running a task reports no change.
- nb_inventory - works when NetBox is served under a path prefix (https://github.com/netbox-community/ansible_modules/issues/1408).
- nb_inventory and all modules - a ``~/.netrc`` on the control node no longer replaces the token (https://github.com/netbox-community/ansible_modules/issues/1406).

New Modules
-----------

- netbox.netbox.netbox_asn_range - Create, update or delete an asn range in NetBox
- netbox.netbox.netbox_bookmark - Create, update or delete a bookmark in NetBox
- netbox.netbox.netbox_cable_bundle - Create, update or delete a cable bundle in NetBox
- netbox.netbox.netbox_circuit_group - Create, update or delete a circuit group in NetBox
- netbox.netbox.netbox_circuit_group_assignment - Create, update or delete a circuit group assignment in NetBox
- netbox.netbox.netbox_config_context_profile - Create, update or delete a config context profile in NetBox
- netbox.netbox.netbox_cooling_feed - Create, update or delete a cooling feed in NetBox
- netbox.netbox.netbox_cooling_intake - Create, update or delete a cooling intake in NetBox
- netbox.netbox.netbox_cooling_intake_template - Create, update or delete a cooling intake template in NetBox
- netbox.netbox.netbox_cooling_outflow - Create, update or delete a cooling outflow in NetBox
- netbox.netbox.netbox_cooling_outflow_template - Create, update or delete a cooling outflow template in NetBox
- netbox.netbox.netbox_cooling_source - Create, update or delete a cooling source in NetBox
- netbox.netbox.netbox_event_rule - Create, update or delete an event rule in NetBox
- netbox.netbox.netbox_ike_policy - Create, update or delete an ike policy in NetBox
- netbox.netbox.netbox_ike_proposal - Create, update or delete an ike proposal in NetBox
- netbox.netbox.netbox_image_attachment - Create, update or delete an image attachment in NetBox
- netbox.netbox.netbox_inventory_item_template - Create, update or delete an inventory item template in NetBox
- netbox.netbox.netbox_ip_range - Create, update or delete an ip range in NetBox
- netbox.netbox.netbox_ipsec_policy - Create, update or delete an ipsec policy in NetBox
- netbox.netbox.netbox_ipsec_profile - Create, update or delete an ipsec profile in NetBox
- netbox.netbox.netbox_ipsec_proposal - Create, update or delete an ipsec proposal in NetBox
- netbox.netbox.netbox_module_bay_template - Create, update or delete a module bay template in NetBox
- netbox.netbox.netbox_module_bay_type - Create, update or delete a module bay type in NetBox
- netbox.netbox.netbox_module_type_profile - Create, update or delete a module type profile in NetBox
- netbox.netbox.netbox_notification - Create, update or delete a notification in NetBox
- netbox.netbox.netbox_notification_group - Create, update or delete a notification group in NetBox
- netbox.netbox.netbox_owner - Create, update or delete an owner in NetBox
- netbox.netbox.netbox_owner_group - Create, update or delete an owner group in NetBox
- netbox.netbox.netbox_provider_account - Create, update or delete a provider account in NetBox
- netbox.netbox.netbox_rack_reservation - Create, update or delete a rack reservation in NetBox
- netbox.netbox.netbox_rack_type - Create, update or delete a rack type in NetBox
- netbox.netbox.netbox_saved_filter - Create, update or delete a saved filter in NetBox
- netbox.netbox.netbox_subscription - Create, update or delete a subscription in NetBox
- netbox.netbox.netbox_table_config - Create, update or delete a table config in NetBox
- netbox.netbox.netbox_tunnel_termination - Create, update or delete a tunnel termination in NetBox
- netbox.netbox.netbox_virtual_circuit - Create, update or delete a virtual circuit in NetBox
- netbox.netbox.netbox_virtual_circuit_termination - Create, update or delete a virtual circuit termination in NetBox
- netbox.netbox.netbox_virtual_circuit_type - Create, update or delete a virtual circuit type in NetBox
- netbox.netbox.netbox_virtual_device_context - Create, update or delete a virtual device context in NetBox
- netbox.netbox.netbox_virtual_machine_type - Create, update or delete a virtual machine type in NetBox
- netbox.netbox.netbox_vlan_translation_policy - Create, update or delete a vlan translation policy in NetBox
- netbox.netbox.netbox_vlan_translation_rule - Create, update or delete a vlan translation rule in NetBox
