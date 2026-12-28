"""Seed vendors, access policies and the evidence-packet workflows.

Setup runs on every cold start, so everything here is idempotent.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from supero.app_setup import AppSetup, PolicyDef, PolicyRule, make_seed_record

from config import AppConfig
from schemas import ALL_SCHEMAS, PUBLIC_SCHEMAS

seed_record = make_seed_record(ALL_SCHEMAS)

TENANT = "default-tenant"

VENDORS = [
    ("github", "GitHub", "https://www.githubstatus.com"),
    ("cloudflare", "Cloudflare", "https://www.cloudflarestatus.com"),
    ("openai", "OpenAI", "https://status.openai.com"),
    ("claude", "Claude", "https://status.claude.com"),
    ("vercel", "Vercel", "https://www.vercel-status.com"),
    ("snowflake", "Snowflake", "https://status.snowflake.com"),
]

# ── Access policies ──────────────────────────────────────────────────────────────────────────
# One explicit rule per role and entity. A second rule for the same pair silently replaces the
# first, so every pair is written out. Rules are literal so build_audit can review them.

OWN = {"filter_field": "owner_username", "filter_match": "$user.name"}
INTERNAL_NOTES = ["internal_blast_radius_notes", "escalation_notes"]
STAMPS = ["workflow_status", "processed_at"]
PACKET_FACTS = ["estimated_credit_usd", "contract_uuid", "commercial_notes", "owner_username",
                "investigation_uuid", "vendor_uuid", "incident_uuid", "submission_uuid",
                "evidence_summary"]

# Run payloads carry contract terms and internal notes.
RUN_PAYLOADS = ["input_data", "output_data", "step_results", "error_message",
                "compensation_errors"]

POLICIES = [
    PolicyDef(role="tenant_admin", default_access="none", rules=[
        PolicyRule(entity="vendor", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        PolicyRule(entity="vendor_contract", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        PolicyRule(entity="vendor_incident", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        PolicyRule(entity="internal_service", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        PolicyRule(entity="investigation", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        PolicyRule(entity="evidence_item", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        PolicyRule(entity="packet_submission", can_create=True, can_read=True, can_update=True,
                   can_delete=True),
        # Packets, their credit and their approval step come only from the workflow, so an admin can
        # decide and publish but never type in a dollar amount.
        # `status` cannot be read-only here: approve_step runs as the admin and would then report
        # success while the packet stays pending.
        PolicyRule(entity="claim_packet", can_read=True, can_update=True,
                   readonly_fields=PACKET_FACTS),
        PolicyRule(entity="approval_step", can_read=True, can_update=True,
                   readonly_fields=["approval_uuid", "step_index", "owner_username"]),
        PolicyRule(entity="desk_notification", can_read=True, can_update=True),
        PolicyRule(entity="audit_entry", can_read=True, can_create=True,
                   stamp_fields=[{"field": "recorded_by", "value": "$user.email"}]),
        PolicyRule(entity="wf:workflow_definition", can_read=True),
        PolicyRule(entity="wf:workflow_instance", can_read=True),
        PolicyRule(entity="wf:workflow_step_log", can_read=True),
    ]),
    PolicyDef(role="tenant_user", default_access="none", rules=[
        PolicyRule(entity="vendor", can_read=True, hidden_fields=["contract_uuid"]),
        PolicyRule(entity="vendor_contract", can_read=False),
        PolicyRule(entity="vendor_incident", can_read=True),
        PolicyRule(entity="internal_service", can_read=True, can_create=True, can_update=True,
                   can_delete=True, readonly_fields=["owner_username"], **OWN),
        PolicyRule(entity="investigation", can_read=True, can_create=True, can_update=True,
                   readonly_fields=["owner_username", "packet_round", *STAMPS],
                   **OWN),
        # Evidence items are append-only for service owners once logged so approved packets cannot
        # have their backing evidence rewritten or deleted afterward.
        PolicyRule(entity="evidence_item", can_read=True, can_create=True,
                   readonly_fields=["owner_username"], **OWN),
        PolicyRule(entity="packet_submission", can_read=True, can_create=True,
                   readonly_fields=["owner_username", "vendor_uuid", "submission_status",
                                    "refusal_reason", "claim_packet_uuid",
                                    "simulate_downstream_failure", *STAMPS], **OWN),
        PolicyRule(entity="claim_packet", can_read=True,
                   hidden_fields=["commercial_notes", "contract_uuid"],
                   readonly_fields=["owner_username", "status", "estimated_credit_usd",
                                    "published_for_viewer", "decision_notes"], **OWN),
        PolicyRule(entity="approval_step", can_read=False),
        PolicyRule(entity="desk_notification", can_read=False),
        PolicyRule(entity="audit_entry", can_read=False),
        PolicyRule(entity="wf:workflow_definition", can_read=False),
        PolicyRule(entity="wf:workflow_instance", can_read=False,
                   hidden_fields=RUN_PAYLOADS),
        PolicyRule(entity="wf:workflow_step_log", can_read=False),
    ]),
    PolicyDef(role="viewer", default_access="none", rules=[
        PolicyRule(entity="vendor", can_read=True,
                   hidden_fields=["contract_uuid", "contract_on_file"]),
        PolicyRule(entity="vendor_contract", can_read=False),
        PolicyRule(entity="vendor_incident", can_read=True),
        PolicyRule(entity="internal_service", can_read=True),
        PolicyRule(entity="investigation", can_read=True, hidden_fields=INTERNAL_NOTES),
        PolicyRule(entity="evidence_item", can_read=False),
        PolicyRule(entity="packet_submission", can_read=False),
        PolicyRule(entity="claim_packet", can_read=True,
                   read_condition=[{"field": "status", "op": "eq", "value": "approved"},
                                   {"field": "published_for_viewer", "op": "eq", "value": "yes"}],
                   hidden_fields=["estimated_credit_usd", "commercial_notes", "contract_uuid",
                                  "decision_notes", "metadata"]),
        PolicyRule(entity="approval_step", can_read=False),
        PolicyRule(entity="desk_notification", can_read=False),
        PolicyRule(entity="audit_entry", can_read=False),
        PolicyRule(entity="wf:workflow_definition", can_read=False),
        PolicyRule(entity="wf:workflow_instance", can_read=False,
                   hidden_fields=RUN_PAYLOADS),
        PolicyRule(entity="wf:workflow_step_log", can_read=False),
    ]),
]

# ── Workflows ────────────────────────────────────────────────────────────────────────────────
# packet_gate   bound to @create packet_submission. Reads everything, decides, and refuses before
#               any downstream write. It then runs the saga and records how that ended.
# packet_saga   the writes, as flat top-level steps, each with its own undo.
#
# Splitting them lets the submission record say "compensated" after a rollback: a run that rolled
# back cannot write its own outcome.


def record(step, entity, field):
    return {"var": f"steps.{step}.output.data.{entity}.{field}"}


def fact(field):
    return {"var": f"steps.facts.output.{field}"}


def read(step_id, entity, uuid):
    return {"id": step_id, "type": "crud_operation", "operation": "read",
            "object_type": f"vsla:{entity}", "record_uuid": uuid, "on_error": "continue"}


def tier(index, field):
    return record("read_contract", "vendor_contract", f"sla_credit_tiers_json.{index}.{field}")


TIERS_VAR = record("read_contract", "vendor_contract", "sla_credit_tiers_json")

# The workflow engine has no `all`, `reduce` or `length`, so each of the four slots is written out.
# An ordering comparison is False for a missing or non-numeric value.
def tier_present(index):
    return {"!=": [record("read_contract", "vendor_contract", f"sla_credit_tiers_json.{index}"),
                   None]}


def tier_in_range(index):
    b = tier(index, "below_uptime_pct")
    c = tier(index, "credit_pct")
    return {"and": [{">": [b, 0]}, {"<=": [b, 100]}, {">": [c, 0]}, {"<=": [c, 100]}]}


TIERS_VALID = {"and": [
    # "0" is a key of an object keyed by position, but never an element of a list of tiers.
    {"!": [{"in": ["0", TIERS_VAR]}]},
    tier_in_range(0),
    *[{"or": [{"!": [tier_present(i)]}, tier_in_range(i)]} for i in range(1, 4)],
    {"!": [tier_present(4)]},
]}


def tier_credit(index):
    b = tier(index, "below_uptime_pct")
    c = tier(index, "credit_pct")
    return {"if": [
        {"and": [{"!=": [b, None]}, {"!=": [c, None]}, {"<": [fact("uptime_pct"), b]}]},
        c,
        0,
    ]}


# Order-independent maximum credit percentage across all four valid tiers; 0 if no tier was missed.
CREDIT_PCT = {"max": [tier_credit(i) for i in range(4)]}

HAS_CONTRACT = {"and": [
    record("read_contract", "vendor_contract", "uuid"),
    {"==": [record("read_contract", "vendor_contract", "vendor_uuid"),
            record("read_incident", "vendor_incident", "vendor_uuid")]}]}
WANTS_CREDIT = {"==": [{"var": "input.request_sla_credit"}, True]}
HAS_DURATION = {"!=": [record("read_incident", "vendor_incident", "duration_minutes"), None]}

# The first matching reason wins; an empty string means the request may go ahead. No reason names a
# contract term, because the service owner who reads it may not see the contract.
REFUSAL_REASON = {"if": [
    {"!": [record("read_investigation", "investigation", "uuid")]},
    "The investigation no longer exists.",
    {"!=": [record("read_investigation", "investigation", "owner_username"),
            {"var": "input.owner_username"}]},
    "The investigation belongs to another service owner.",
    {"!": [record("read_service", "internal_service", "uuid")]},
    "The internal service behind this investigation no longer exists.",
    {"!=": [record("read_service", "internal_service", "owner_username"),
            {"var": "input.owner_username"}]},
    "The internal service belongs to another service owner.",
    {"==": [record("read_investigation", "investigation", "investigation_state"),
            "packet_submitted"]},
    "A packet was already submitted for this investigation.",
    {"!=": [record("read_investigation", "investigation", "investigation_state"), "confirmed"]},
    "Impact is not confirmed yet. Confirm it on the investigation, then submit again.",
    {"!": [record("read_incident", "vendor_incident", "uuid")]},
    "The vendor incident behind this investigation no longer exists.",
    {"!": [record("read_vendor", "vendor", "uuid")]},
    "The vendor behind this incident no longer exists.",
    {"and": [WANTS_CREDIT, {"!": [fact("has_contract")]}]},
    "No contract terms are on file for this vendor, so an SLA credit cannot be requested.",
    {"and": [WANTS_CREDIT, {"!": [record("read_incident", "vendor_incident", "resolved_at")]}]},
    "The vendor incident is still open. Request the credit once it is resolved.",
    {"and": [WANTS_CREDIT, {"!": [HAS_DURATION]}]},
    "The vendor incident has no recorded duration, so an SLA credit cannot be estimated.",
    {"and": [WANTS_CREDIT, {"!": [fact("tiers_valid")]}]},
    "Contract credit tiers are invalid or exceed four tiers; ask an admin to review them.",
    {"and": [WANTS_CREDIT, {">": [fact("days_since_resolved"),
                                  record("read_contract", "vendor_contract",
                                         "claim_window_days")]}]},
    "The vendor's claim window for this incident has closed.",
    {"and": [WANTS_CREDIT, {"==": [{"var": "steps.tier_eval.output.credit_pct"}, 0]}]},
    "This outage did not breach any SLA credit tier on the vendor contract.",
    ""]}

SAGA_STATUS = {"var": "steps.run_saga.output.output.status"}
MISSING_UUID = "00000000-0000-4000-8000-000000000000"


def finish(step_id, status, **data):
    return {"id": step_id, "type": "crud_operation", "operation": "update",
            "object_type": "vsla:packet_submission", "record_uuid": "{{input.submission_uuid}}",
            "data": {"submission_status": status, "workflow_status": "processed",
                     "processed_at": "{{context.timestamp}}", **data}}


def undo_create(entity):
    return {"kind": "automatic", "type": "crud_operation", "operation": "delete",
            "object_type": f"vsla:{entity}", "record_uuid": "{{step.output.uuid}}"}


def create(step_id, entity, data):
    return {"id": step_id, "type": "crud_operation", "operation": "create",
            "object_type": f"vsla:{entity}",
            "data": data, "compensate": undo_create(entity)}


PACKET_GATE = {
    "workflow_id": "packet_gate", "display_name": "Evidence packet gate",
    "description": "Refuses a packet request that cannot succeed, else runs the packet saga.",
    "version": "1.2.2", "enabled": True, "status": "Active", "on_error": "stop",
    "run_roles": ["staff"],
    "input_schema": {
        "submission_uuid": {"type": "string", "required": True},
        "investigation_uuid": {"type": "string", "required": True},
        "owner_username": {"type": "string", "required": False},
        "evidence_summary": {"type": "string", "required": False},
        "request_sla_credit": {"type": "boolean", "required": False},
        "simulate_downstream_failure": {"type": "boolean", "required": False},
    },
    "steps": [
        read("read_investigation", "investigation", "{{input.investigation_uuid}}"),
        # Every chained read is guarded because an empty record_uuid aborts the whole workflow run.
        {"id": "investigation_found", "type": "condition",
         "rule": {"!!": [record("read_investigation", "investigation", "uuid")]},
         "then_steps": [
             {"id": "incident_linked", "type": "condition",
              "rule": {"!!": [record("read_investigation", "investigation", "incident_uuid")]},
              "then_steps": [read("read_incident", "vendor_incident",
                                  "{{steps.read_investigation.output.data.investigation.incident_uuid}}")],
              "else_steps": []},
             {"id": "service_linked", "type": "condition",
              "rule": {"!!": [record("read_investigation", "investigation", "service_uuid")]},
              "then_steps": [read("read_service", "internal_service",
                                  "{{steps.read_investigation.output.data.investigation.service_uuid}}")],
              "else_steps": []},
         ],
         "else_steps": []},
        {"id": "vendor_linked", "type": "condition",
         "rule": {"!!": [record("read_incident", "vendor_incident", "vendor_uuid")]},
         "then_steps": [read("read_vendor", "vendor",
                             "{{steps.read_incident.output.data.vendor_incident.vendor_uuid}}")],
         "else_steps": []},
        {"id": "contract_linked", "type": "condition",
         "rule": {"!!": [record("read_vendor", "vendor", "contract_uuid")]},
         "then_steps": [read("read_contract", "vendor_contract",
                             "{{steps.read_vendor.output.data.vendor.contract_uuid}}")],
         "else_steps": []},
        {"id": "facts", "type": "transform", "output_map": {
            "has_contract": {"$expr": {"!!": [HAS_CONTRACT]}},
            "tiers_valid": {"$expr": {"!!": [TIERS_VALID]}},
            # One packet per investigation and round. A double submit collides on this name (409)
            # before anything else is written; reopening after a rejection starts a new round.
            "packet_name": {"$expr": {"cat": [
                "packet-", {"var": "input.investigation_uuid"}, "-r",
                {"if": [record("read_investigation", "investigation", "packet_round"),
                        record("read_investigation", "investigation", "packet_round"), 1]}]}},
            "days_since_resolved": {"$expr": {"if": [
                record("read_incident", "vendor_incident", "resolved_at"),
                {"date_diff_days": [record("read_incident", "vendor_incident", "resolved_at"),
                                    {"now": []}, "UTC"]},
                0]}},
            # Share of a 30-day month (43,200 minutes) this one incident left available.
            "uptime_pct": {"$expr": {"-": [100, {"/": [
                {"*": [100, {"min": [43200, {"if": [
                    record("read_incident", "vendor_incident", "duration_minutes"),
                    record("read_incident", "vendor_incident", "duration_minutes"), 0]}]}]},
                43200]}]}},
        }},
        {"id": "tier_eval", "type": "transform", "output_map": {
            "credit_pct": {"$expr": {"if": [
                {"and": [WANTS_CREDIT, fact("has_contract"), fact("tiers_valid"), HAS_DURATION]},
                CREDIT_PCT,
                None,
            ]}},
        }},
        {"id": "decision", "type": "transform", "output_map": {
            "reason": {"$expr": REFUSAL_REASON},
            "credit_pct": {"$expr": {"var": "steps.tier_eval.output.credit_pct"}},
        }},
        {"id": "credit", "type": "transform", "output_map": {
            "usd": {"$expr": {"if": [
                {"==": [{"var": "steps.decision.output.credit_pct"}, None]}, None,
                {"round": [{"/": [{"*": [
                    record("read_contract", "vendor_contract", "annual_contract_value_usd"),
                    {"var": "steps.decision.output.credit_pct"}]}, 1200]}, 2]}]}},
            "contract_uuid": {"$expr": {"if": [
                {"==": [{"var": "steps.decision.output.credit_pct"}, None]}, None,
                record("read_contract", "vendor_contract", "uuid")]}},
            "notes": {"$expr": {"if": [
                {"==": [{"var": "steps.decision.output.credit_pct"}, None]}, None,
                {"cat": ["Estimate: ", {"var": "steps.decision.output.credit_pct"},
                         "% of one month's fee. This incident alone left ",
                         {"round": [fact("uptime_pct"), 3]},
                         "% uptime over a 30-day month."]}]}},
        }},
        {"id": "may_proceed", "type": "condition",
         "rule": {"==": [{"var": "steps.decision.output.reason"}, ""]},
         "else_steps": [
             finish("refuse", "refused", refusal_reason="{{steps.decision.output.reason}}")],
         "then_steps": [
             {"id": "run_saga", "type": "service_call", "service": "workflows",
              "operation": "run_workflow", "on_error": "continue",
              "input_map": {"workflow_id": "packet_saga", "input": {
                  "submission_uuid": "{{input.submission_uuid}}",
                  "investigation_uuid": "{{input.investigation_uuid}}",
                  "owner_username": "{{input.owner_username}}",
                  "packet_name": "{{steps.facts.output.packet_name}}",
                  "vendor_uuid": "{{steps.read_vendor.output.data.vendor.uuid}}",
                  "incident_uuid": "{{steps.read_incident.output.data.vendor_incident.uuid}}",
                  "subject": "{{steps.read_vendor.output.data.vendor.display_name}}: "
                             "{{steps.read_incident.output.data.vendor_incident.title}}",
                  "service_name":
                      "{{steps.read_service.output.data.internal_service.display_name}}",
                  "evidence_summary": "{{input.evidence_summary}}",
                  "estimated_credit_usd": "{{steps.credit.output.usd}}",
                  "contract_uuid": "{{steps.credit.output.contract_uuid}}",
                  "commercial_notes": "{{steps.credit.output.notes}}",
                  "simulate_downstream_failure": "{{input.simulate_downstream_failure}}",
              }}},
             # "compensated" is only recorded when the saga itself reports it. Anything else that is
             # not a clean finish (never started, or an undo failed) is left for a person.
             {"id": "outcome", "type": "transform", "output_map": {
                 "status": {"$expr": {"if": [
                     {"==": [SAGA_STATUS, "completed"]}, "submitted",
                     {"==": [SAGA_STATUS, "compensated"]}, "compensated",
                     "needs_attention"]}},
                 "reason": {"$expr": {"if": [
                     {"==": [SAGA_STATUS, "completed"]}, "",
                     {"==": [SAGA_STATUS, "compensated"]},
                     ("A later step failed, so every change was rolled back. "
                      "Nothing was sent for approval."),
                     "The packet workflow did not finish cleanly. An admin needs to check it."]}},
                 "packet_uuid": {"$expr": {"if": [
                     {"==": [SAGA_STATUS, "completed"]},
                     {"var": "steps.run_saga.output.output.output_data.create_packet.uuid"},
                     None]}},
             }},
             finish("record_outcome", "{{steps.outcome.output.status}}",
                    vendor_uuid="{{steps.read_vendor.output.data.vendor.uuid}}",
                    refusal_reason="{{steps.outcome.output.reason}}",
                    claim_packet_uuid="{{steps.outcome.output.packet_uuid}}")]},
    ],
}

PACKET_SAGA = {
    "workflow_id": "packet_saga", "display_name": "Evidence packet saga",
    "description": "Creates the packet, locks the investigation, asks for approval, logs, notifies.",
    "version": "1.1.2", "enabled": True, "status": "Active", "on_error": "compensate",
    "run_roles": ["staff"],
    "input_schema": {
        **{name: {"type": "string", "required": True} for name in (
            "submission_uuid", "investigation_uuid", "vendor_uuid",
            "incident_uuid", "subject", "packet_name")},
        **{name: {"type": "string", "required": False} for name in (
            "owner_username", "service_name", "evidence_summary", "contract_uuid",
            "commercial_notes")},
        "estimated_credit_usd": {"type": "float", "required": False},
        "simulate_downstream_failure": {"type": "boolean", "required": False},
    },
    "steps": [
        # Chosen in here because the engine refuses a nested run whose input names an unknown uuid.
        {"id": "pick_checkpoint", "type": "transform", "output_map": {
            "uuid": {"$expr": {"if": [
                {"==": [{"var": "input.simulate_downstream_failure"}, True]},
                MISSING_UUID, {"var": "input.submission_uuid"}]}}},
         "compensate": {"kind": "none", "reason": "writes nothing"}},
        # First on purpose: a duplicate request fails here on the unique name, before it could touch
        # (or, while undoing itself, unlock) the investigation the first request locked.
        create("create_packet", "claim_packet", {
            "name": "{{input.packet_name}}", "display_name": "{{input.subject}}",
            "status": "draft", "subject": "{{input.subject}}",
            "approval_type": "sla_evidence_packet", "description": "{{input.service_name}}",
            "total_steps": 1, "investigation_uuid": "{{input.investigation_uuid}}",
            "vendor_uuid": "{{input.vendor_uuid}}", "incident_uuid": "{{input.incident_uuid}}",
            "submission_uuid": "{{input.submission_uuid}}",
            "owner_username": "{{input.owner_username}}",
            "evidence_summary": "{{input.evidence_summary}}", "published_for_viewer": "no",
            "contract_uuid": "{{input.contract_uuid}}",
            "estimated_credit_usd": "{{input.estimated_credit_usd}}",
            "commercial_notes": "{{input.commercial_notes}}"}),
        {"id": "lock_investigation", "type": "crud_operation", "operation": "update",
         "object_type": "vsla:investigation", "record_uuid": "{{input.investigation_uuid}}",
         "data": {"investigation_state": "packet_submitted"},
         "compensate": {"kind": "automatic", "type": "crud_operation", "operation": "update",
                        "object_type": "vsla:investigation",
                        "record_uuid": "{{input.investigation_uuid}}",
                        "input_map": {"investigation_state": "confirmed"}}},
        create("create_step", "approval_step", {
            "name": "step-1-{{input.submission_uuid}}", "status": "pending", "step_index": 1,
            "owner_username": "{{input.owner_username}}",
            "approval_uuid": "{{steps.create_packet.output.uuid}}"}),
        {"id": "submit_approval", "type": "service_call", "service": "approval",
         "operation": "submit_approval",
         "input_map": {"approval_uuid": "{{steps.create_packet.output.uuid}}",
                       "extending_schema": "vsla:claim_packet",
                       "step_extending_schema": "vsla:approval_step"},
         "compensate": {"kind": "automatic", "service": "approval",
                        "operation": "withdraw_approval",
                        "input_map": {"approval_uuid": "{{step.output.record_uuid}}",
                                      "extending_schema": "vsla:claim_packet"}}},
        create("write_audit", "audit_entry", {
            "name": "audit-submitted-{{input.submission_uuid}}", "entity_type": "claim_packet",
            "entity_uuid": "{{steps.create_packet.output.uuid}}",
            "actor": "{{input.owner_username}}", "action": "packet_submitted",
            "details": "{{input.subject}}"}),
        create("create_notice", "desk_notification", {
            "name": "notice-{{input.submission_uuid}}", "status": "queued",
            "title": "Evidence packet waiting for approval", "body": "{{input.subject}}",
            "priority": "normal", "channel": "in_app", "recipient_role": "tenant_admin",
            "action_url": "#/packets/{{steps.create_packet.output.uuid}}",
            "claim_packet_uuid": "{{steps.create_packet.output.uuid}}"}),
        # The platform's built-in inverse maps notification_id, which neither operation has:
        # send_notification returns record_uuid and archive_notification needs notification_uuid
        # plus extending_schema. So the undo is written out by hand.
        {"id": "send_notice", "type": "service_call", "service": "notification",
         "operation": "send_notification",
         "input_map": {"notification_uuid": "{{steps.create_notice.output.uuid}}",
                       "extending_schema": "vsla:desk_notification"},
         "compensate": {"kind": "automatic", "service": "notification",
                        "operation": "archive_notification",
                        "input_map": {"notification_uuid": "{{step.output.record_uuid}}",
                                      "extending_schema": "vsla:desk_notification"}}},
        # Reads the submission back. A simulated failure points this at a uuid that does not
        # exist, so the step fails after every write above and the engine undoes them in reverse.
        {"id": "checkpoint", "type": "crud_operation", "operation": "read",
         "object_type": "vsla:packet_submission", "record_uuid": "{{steps.pick_checkpoint.output.uuid}}",
         "compensate": {"kind": "none", "reason": "read only"}},
    ],
}

WORKFLOW_DEFINITIONS = [PACKET_SAGA, PACKET_GATE]

EVENT_BINDINGS = [
    {"event": "@create:vsla:packet_submission", "workflow_id": "packet_gate",
     "input_map": {
         "submission_uuid": "uuid",
         "investigation_uuid": "investigation_uuid",
         "owner_username": "owner_username",
         "evidence_summary": "evidence_summary",
         "request_sla_credit": "request_sla_credit",
         "simulate_downstream_failure": "simulate_downstream_failure",
     }},
]


def seed_vendors(s, base, domain, tenant_uuid, progress):
    """Vendors only. Incidents are real and arrive with the first sync, never from a seed."""
    seeded = 0
    for slug, title, url in VENDORS:
        rec = {"name": slug, "display_name": title, "slug": slug, "statuspage_base_url": url,
               "active": True, "description": f"{title} public status page"}
        if seed_record(s, base, domain, "Vendor", rec, progress=progress, tenant_name=TENANT):
            seeded += 1
    progress.ok(f"Seeded {seeded} vendors.")


def main():
    setup = AppSetup(AppConfig(), ALL_SCHEMAS, PUBLIC_SCHEMAS)
    return setup.run(seed_fn=seed_vendors, policies=POLICIES,
                     workflow_definitions=WORKFLOW_DEFINITIONS, event_bindings=EVENT_BINDINGS)


if __name__ == "__main__":
    main()
