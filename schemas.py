"""Data model for the Vendor Incident Investigation & SLA Evidence Desk (namespace vsla).

Every schema dict carries the literal namespace: the Supero SDK reads it by static AST parsing.
`status` / `state` are stripped from non-admin writes, so fields a service owner moves are named
`*_state` and guarded by `state_rules`.
"""

Vendor = {
    "schema_type": "object", "name": "Vendor", "namespace": "vsla", "parent_type": "tenant",
    "sharing": "tenant",
    "description": "A third-party provider whose public Statuspage v2 incident feed the desk syncs.",
    "attributes": [
        {"name": "slug", "type": "string", "mandatory": True, "pattern": "^[a-z0-9][a-z0-9-]*$"},
        {"name": "statuspage_base_url", "type": "string", "mandatory": True},
        {"name": "active", "type": "boolean", "default-value": True},
        {"name": "last_synced_at", "type": "datetime"},
        # Tells service owners a credit can be requested, without exposing any contract term.
        {"name": "contract_on_file", "type": "boolean", "default-value": False},
        {"name": "contract_uuid", "type": "string"},
    ],
}

VendorContract = {
    "schema_type": "object", "name": "VendorContract", "namespace": "vsla",
    "parent_type": "tenant",
    "description": "Admin-entered commercial and SLA terms for one vendor; never visible to other roles.",
    "attributes": [
        {"name": "vendor_uuid", "type": "string", "mandatory": True},
        {"name": "annual_contract_value_usd", "type": "float", "mandatory": True, "min-value": 0},
        {"name": "negotiated_discount_pct", "type": "float", "min-value": 0, "max-value": 100},
        {"name": "sla_target_pct", "type": "float", "mandatory": True,
         "min-value": 0, "max-value": 100},
        {"name": "claim_window_days", "type": "integer", "mandatory": True, "min-value": 1},
        # [{"below_uptime_pct": 99.0, "credit_pct": 25}, ...], lowest threshold first, at most 4.
        {"name": "sla_credit_tiers_json", "type": "json", "mandatory": True},
        {"name": "renewal_leverage_notes", "type": "text"},
    ],
}

VendorIncident = {
    "schema_type": "object", "name": "VendorIncident", "namespace": "vsla",
    "parent_type": "tenant", "sharing": "tenant",
    "description": "A public vendor incident; its name is <vendor_slug>-<external_id>, so a re-sync answers 409.",
    "attributes": [
        {"name": "vendor_uuid", "type": "string", "mandatory": True},
        {"name": "external_id", "type": "string", "mandatory": True},
        {"name": "title", "type": "string", "mandatory": True},
        {"name": "impact", "type": "string", "default-value": "none"},
        {"name": "status", "type": "string", "default-value": "investigating"},
        {"name": "started_at", "type": "datetime"},
        {"name": "resolved_at", "type": "datetime"},
        {"name": "duration_minutes", "type": "integer", "min-value": 0},
        {"name": "affected_components_json", "type": "json"},
        {"name": "source_url", "type": "string"},
    ],
}

InternalService = {
    "schema_type": "object", "name": "InternalService", "namespace": "vsla",
    "parent_type": "tenant",
    "description": "An internal service, its owner, and the vendor it depends on most.",
    "attributes": [
        {"name": "slug", "type": "string", "mandatory": True, "pattern": "^[a-z0-9][a-z0-9-]*$"},
        {"name": "owner_username", "type": "string"},
        {"name": "criticality", "type": "string",
         "values": ["tier_1", "tier_2", "tier_3"], "default-value": "tier_2"},
        {"name": "primary_vendor_uuid", "type": "string"},
    ],
}

Investigation = {
    "schema_type": "object", "name": "Investigation", "namespace": "vsla",
    "parent_type": "tenant",
    "description": "A service owner's assessment of whether one vendor incident hurt one internal service.",
    "attributes": [
        {"name": "incident_uuid", "type": "string", "mandatory": True},
        {"name": "service_uuid", "type": "string", "mandatory": True},
        {"name": "owner_username", "type": "string"},
        {"name": "impact_confirmed", "type": "boolean", "default-value": False},
        {"name": "customer_impact_summary", "type": "text"},
        {"name": "internal_blast_radius_notes", "type": "text"},
        {"name": "escalation_notes", "type": "text"},
        # Raised by the admin who reopens after a rejection, so a second packet gets its own name.
        {"name": "packet_round", "type": "integer", "default-value": 1, "min-value": 1},
        {"name": "investigation_state", "type": "string", "default-value": "open",
         "values": ["open", "confirmed", "dismissed", "packet_submitted"]},
        {"name": "workflow_status", "type": "string"},
        {"name": "processed_at", "type": "datetime"},
    ],
    # Only the saga may lock an investigation as packet_submitted: the project, domain and platform
    # roles are the server key and the workflow engine, never an app user. The reverse
    # move exists so the saga can undo the lock and an admin can reopen after a rejection.
    "state_rules": {"field": "investigation_state", "states": {
        "open": {"initial": True, "to": {"confirmed": ["tenant_user", "tenant_admin"],
                                       "dismissed": ["tenant_user", "tenant_admin"]}},
        "confirmed": {"to": {"open": ["tenant_user", "tenant_admin"],
                             "dismissed": ["tenant_user", "tenant_admin"],
                             "packet_submitted": ["project_admin", "domain_admin", "platform_admin"]}},
        "dismissed": {"to": {"open": ["tenant_user", "tenant_admin"]}},
        "packet_submitted": {"to": {"confirmed": ["project_admin", "domain_admin", "platform_admin",
                                              "tenant_admin"]},
                             "locked": ["customer_impact_summary", "impact_confirmed",
                                        "incident_uuid", "service_uuid"],
                             "deletable": False},
    }},
    # An investigation cannot be moved to another service or incident. Not readonly_fields in the
    # policy: the platform strips those on create too, and both fields are mandatory.
    "write_once": ["incident_uuid", "service_uuid"],
    # A service owner can only investigate a service they can read, i.e. their own.
    "create_requires": [
        {"parent": "service_uuid", "type": "vsla:internal_service",
         "when": {"op": "and", "conditions": [{"field": "slug", "op": "exists", "value": True}]},
         "code": "SERVICE_NOT_OWNED", "message": "Choose one of your own services."},
        {"parent": "incident_uuid", "type": "vsla:vendor_incident",
         "when": {"op": "and",
                  "conditions": [{"field": "external_id", "op": "exists", "value": True}]},
         "code": "INCIDENT_NOT_FOUND", "message": "That vendor incident no longer exists."},
    ],
    "validations": [
        {"id": "confirmed-needs-impact",
         "when": {"==": [{"var": "investigation_state"}, "confirmed"]},
         "assert": {"and": [{"==": [{"var": "impact_confirmed"}, True]},
                            {"!!": [{"var": "customer_impact_summary"}]}]},
         "message": "Confirming impact needs a customer impact summary.", "severity": "error"},
    ],
}

EvidenceItem = {
    "schema_type": "object", "name": "EvidenceItem", "namespace": "vsla",
    "parent_type": "tenant",
    "description": "One piece of proof attached to an investigation: log, metric, snapshot or ticket.",
    "attributes": [
        {"name": "investigation_uuid", "type": "string", "mandatory": True},
        {"name": "owner_username", "type": "string"},
        {"name": "kind", "type": "string", "mandatory": True,
         "values": ["log_excerpt", "metric", "status_snapshot", "customer_ticket"]},
        {"name": "summary", "type": "text", "mandatory": True},
        {"name": "observed_at", "type": "datetime"},
        {"name": "reference_url", "type": "string"},
    ],
    "create_requires": [
        {"parent": "investigation_uuid", "type": "vsla:investigation",
         "when": {"op": "and", "conditions": [
             {"field": "investigation_state", "op": "in", "value": ["open", "confirmed"]}]},
         "code": "INVESTIGATION_CLOSED",
         "message": "Evidence can only be added while the investigation is open or confirmed."},
    ],
}

PacketSubmission = {
    "schema_type": "object", "name": "PacketSubmission", "namespace": "vsla",
    "parent_type": "tenant",
    "description": "A request to turn an investigation into an evidence packet; its creation starts the workflow.",
    "attributes": [
        {"name": "investigation_uuid", "type": "string", "mandatory": True},
        {"name": "vendor_uuid", "type": "string"},
        {"name": "owner_username", "type": "string"},
        {"name": "evidence_summary", "type": "text"},
        {"name": "request_sla_credit", "type": "boolean", "default-value": False},
        # Admin-only switch that makes the saga's last step fail, to prove the rollback.
        {"name": "simulate_downstream_failure", "type": "boolean", "default-value": False},
        {"name": "submission_status", "type": "string", "default-value": "pending",
         "values": ["pending", "submitted", "refused", "compensated", "needs_attention"]},
        {"name": "refusal_reason", "type": "text"},
        {"name": "claim_packet_uuid", "type": "string"},
        {"name": "workflow_status", "type": "string"},
        {"name": "processed_at", "type": "datetime"},
    ],
    # The workflow runs with the server's key, so ownership is settled here: the investigation
    # must be readable by the person submitting. Its state is judged by the workflow instead, so a
    # premature request is kept as a refused record with a reason.
    "create_requires": [
        {"parent": "investigation_uuid", "type": "vsla:investigation",
         "when": {"op": "and", "conditions": [
             {"field": "investigation_state", "op": "exists", "value": True}]},
         "code": "INVESTIGATION_NOT_OWNED",
         "message": "You can only submit a packet for your own investigation."},
    ],
}

ClaimPacket = {
    "schema_type": "object", "name": "ClaimPacket", "namespace": "vsla",
    "parent_type": "tenant", "extends": "approval:base_approval",
    "description": "The evidence packet an admin approves; its lifecycle belongs to the approval service.",
    "attributes": [
        {"name": "investigation_uuid", "type": "string", "mandatory": True},
        {"name": "vendor_uuid", "type": "string", "mandatory": True},
        {"name": "incident_uuid", "type": "string"},
        {"name": "submission_uuid", "type": "string"},
        {"name": "owner_username", "type": "string"},
        {"name": "contract_uuid", "type": "string"},
        {"name": "evidence_summary", "type": "text"},
        # A yes/no string on purpose: a boolean in a read_condition matches no row on this platform.
        {"name": "published_for_viewer", "type": "string", "values": ["no", "yes"],
         "default-value": "no"},
        {"name": "estimated_credit_usd", "type": "float", "min-value": 0},
        {"name": "commercial_notes", "type": "text"},
    ],
    # A credit can only be stored next to a contract record that really exists.
    "create_requires": [
        {"parent": "contract_uuid", "type": "vsla:vendor_contract", "optional": True,
         "when": {"op": "and", "conditions": [
             {"field": "vendor_uuid", "op": "exists", "value": True}]},
         "code": "CONTRACT_NOT_FOUND", "message": "The contract behind this credit is missing."},
    ],
    # No `validations` here: the platform does not evaluate them (nor the base's status enum) once a
    # schema extends a service base. No `state_rules` on status either: the approval service owns it.
    # The guards are the access policy (setup.py): credit fields are read-only for every person, and
    # a viewer's rows must be both approved and published.
}

ApprovalStep = {
    "schema_type": "object", "name": "ApprovalStep", "namespace": "vsla",
    "parent_type": "tenant", "extends": "approval:base_approval_step",
    "description": "The single admin decision step of an evidence packet, created by the workflow.",
    # Carries the requester, so the approval service can refuse a self-approval.
    "attributes": [{"name": "owner_username", "type": "string"}],
}

DeskNotification = {
    "schema_type": "object", "name": "DeskNotification", "namespace": "vsla",
    "parent_type": "tenant", "extends": "notification:base_notification",
    "description": "An in-app notice telling admins that an evidence packet is waiting for a decision.",
    "attributes": [
        {"name": "recipient_role", "type": "string", "default-value": "tenant_admin"},
        {"name": "claim_packet_uuid", "type": "string"},
    ],
}

AuditEntry = {
    "schema_type": "object", "name": "AuditEntry", "namespace": "vsla", "parent_type": "tenant",
    "description": "An append-only record of who did what to a packet, contract or publication.",
    "attributes": [
        {"name": "entity_type", "type": "string", "mandatory": True},
        {"name": "entity_uuid", "type": "string", "mandatory": True},
        {"name": "actor", "type": "string"},
        # Stamped by the platform on an admin's own create, so an admin cannot sign as someone else.
        {"name": "recorded_by", "type": "string"},
        {"name": "action", "type": "string", "mandatory": True},
        {"name": "details", "type": "text"},
    ],
}

ALL_SCHEMAS = [
    Vendor, VendorContract, VendorIncident, InternalService, Investigation, EvidenceItem,
    PacketSubmission, ClaimPacket, ApprovalStep, DeskNotification, AuditEntry,
]
PUBLIC_SCHEMAS = []
