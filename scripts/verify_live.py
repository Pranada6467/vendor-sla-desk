#!/usr/bin/env python3
"""Prove the desk's rules against a running app, reading raw JSON as each role.

    python3 scripts/verify_live.py --base http://localhost:5648 [--json out.json] [--keep]

It signs in as the four demo accounts from .env, creates its own `probe-…` vendors, incidents and
investigations, runs every packet outcome, then deletes what it made. Passwords, tokens and keys
are never printed. Exit code 0 means every check passed and the cleanup finished.
"""

import argparse
import json
import os
import pathlib
import ssl
import sys
import time
import urllib.error
import urllib.request
from concurrent import futures
from datetime import UTC, datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROLES = {"admin": "ADMIN", "alice": "ALICE", "bob": "BOB", "viewer": "AUDITOR"}
ENTITIES = ["vendor", "vendor_contract", "vendor_incident", "internal_service", "investigation",
            "evidence_item", "packet_submission", "claim_packet", "approval_step",
            "desk_notification", "audit_entry"]
# Children first, so nothing is deleted while a rule still points at it.
CLEANUP = ["approval_step", "desk_notification", "audit_entry", "claim_packet",
           "packet_submission", "evidence_item", "investigation", "internal_service",
           "vendor_incident", "vendor_contract", "vendor"]
REQUIRED_ENV = (
    "SUPERO_DOMAIN", "SUPERO_API_BASE", "SUPERO_PROJECT", "SUPERO_PROJECT_UUID", "SUPERO_API_KEY",
    *(f"VSLA_{label}_{part}" for label in ROLES.values() for part in ("EMAIL", "PASSWORD")),
)


def load_env():
    env = {}
    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip("'\"")
    for key, value in os.environ.items():
        if value:
            env[key] = value
    return env


def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


ENV = {}
TLS = ssl_context()
DOMAIN = ""
API = ""


def init_env():
    global ENV, DOMAIN, API
    ENV = load_env()
    missing = [key for key in REQUIRED_ENV if not ENV.get(key)]
    if missing:
        sys.exit(f"Missing required .env or environment variables: {', '.join(missing)}")
    DOMAIN = ENV["SUPERO_DOMAIN"]
    API = ENV["SUPERO_API_BASE"].rstrip("/")


def http(method, url, body=None, headers=None, timeout=30):
    request = urllib.request.Request(
        url, method=method, data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 vsla-verify",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout,
                                    context=TLS if url.startswith("https") else None) as reply:
            status, raw = reply.status, reply.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (TimeoutError, ConnectionError, urllib.error.URLError) as error:
        return 0, {"error": f"no answer: {error}"}
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw[:300].decode("utf8", "replace")


def together(*calls):
    with futures.ThreadPoolExecutor(max_workers=10) as pool:
        return [f.result() for f in [pool.submit(call) for call in calls]]


class Desk:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.run = f"probe-{int(time.time())}"
        self.headers = {"key": {"X-API-Key": ENV["SUPERO_API_KEY"], "X-Domain": DOMAIN}}
        self.checks, self.matrix, self.gaps = [], {}, []
        # Uuids this run made; packets and their side records are found through these.
        self.made = {entity: set() for entity in ENTITIES}

    # ── plumbing ──
    def login(self, role):
        prefix = f"VSLA_{ROLES[role]}"
        email = ENV[f"{prefix}_EMAIL"]
        status, body = http("POST", f"{API}/api/v1/auth/login", {
            "domain": DOMAIN, "domain_name": DOMAIN, "project": ENV["SUPERO_PROJECT"],
            "project_name": ENV["SUPERO_PROJECT"], "email": email, "username": email,
            "password": ENV[f"{prefix}_PASSWORD"]})
        nested = body.get("auth", {}) if isinstance(body, dict) else {}
        token = (nested.get("access_token") or nested.get("token") or
                 (body.get("access_token") or body.get("token") if isinstance(body, dict) else None))
        if status != 200 or not token:
            sys.exit(f"{role} cannot sign in: HTTP {status}")
        self.headers[role] = {"Authorization": f"Bearer {token}", "X-Domain": DOMAIN,
                              "X-Tenant": "default-tenant"}

    def crud(self, role, method, entity, uuid="", body=None):
        entity = entity if ":" in entity else f"vsla:{entity}"
        # The server key talks to the platform directly; people go through the app like a browser.
        base = API if role == "key" else self.base
        return http(method, f"{base}/api/v1/crud/{DOMAIN}/{entity}{'/' + uuid if uuid else ''}",
                    body, self.headers[role])

    def rows(self, role, entity, field=None, value=None):
        """Matching rows across pages, asked for by filter so a full table cannot hide one."""
        entity = entity if ":" in entity else f"vsla:{entity}"
        base = API if role == "key" else self.base
        page_size, offset, total = 200, 0, []
        for _ in range(100):  # run logs pile up across probe runs
            body = {"type": entity, "limit": page_size, "offset": offset}
            if field:
                body["filter"] = {"op": "and",
                                  "conditions": [{"field": field, "op": "eq", "value": value}]}
            status, reply = http("POST", f"{base}/api/v1/crud/{DOMAIN}/query", body,
                                 self.headers[role])
            found = reply.get("results") if isinstance(reply, dict) else None
            if status != 200 or not isinstance(found, list):
                return status, None
            total.extend(found)
            if len(found) < page_size:
                return 200, total
            offset += len(found)
        return 500, None

    def must_rows(self, role, entity, field=None, value=None):
        status, found = self.rows(role, entity, field, value)
        if status != 200 or found is None:
            raise RuntimeError(f"query {role} {entity} failed: HTTP {status}")
        return found

    def get(self, role, entity, uuid):
        status, body = self.crud(role, "GET", entity, uuid)
        data = body.get("data", body) if isinstance(body, dict) else {}
        if isinstance(data, dict) and len(data) == 1 and isinstance(next(iter(data.values())), dict):
            data = next(iter(data.values()))
        return status, data if isinstance(data, dict) else {}

    def create(self, role, entity, **data):
        name = data.pop("name", None) or f"{self.run}-{entity}-{len(self.made[entity])}"
        status, body = self.crud(role, "POST", entity, body={
            "name": name, "display_name": name, "parent_type": "tenant", **data})
        uuid = None
        if isinstance(body, dict):
            uuid = body.get("uuid")
            for value in (body.get("data") or {}).values() if not uuid else ():
                uuid = uuid or (value.get("uuid") if isinstance(value, dict) else None)
        if uuid:
            self.made[entity].add(uuid)
        return status, uuid, body

    def must(self, role, entity, **data):
        """A fixture. A dropped connection (0 or 502) is retried here, never inside a check."""
        data.setdefault("name", f"{self.run}-{entity}-{len(self.made[entity])}")
        for _ in range(3):
            status, uuid, body = self.create(role, entity, **dict(data))
            if status == 409:   # an earlier attempt landed although its answer was lost
                found = self.must_rows("key", entity, "name", data["name"])
                uuid = found[0]["uuid"] if found else None
                self.made[entity].update(r["uuid"] for r in found)
            if uuid or status not in (0, 502):
                break
            time.sleep(1)
        if not uuid:
            raise RuntimeError(f"fixture {entity} failed: HTTP {status} {json.dumps(body)[:300]}")
        return uuid

    def check(self, name, passed, evidence):
        self.checks.append({"check": name, "passed": bool(passed), "evidence": str(evidence)})
        print(f"{'PASS' if passed else 'FAIL'}  {name}  [{evidence}]", flush=True)

    def approval(self, role, operation, packet, notes):
        return http("POST", f"{self.base}/api/v1/services/execute", {
            "service_id": "approval", "operation": operation, "domain": DOMAIN,
            "project_uuid": ENV["SUPERO_PROJECT_UUID"], "input": {
                "approval_uuid": packet, "decision_notes": notes,
                "extending_schema": "vsla:claim_packet",
                "step_extending_schema": "vsla:approval_step"}}, self.headers[role])

    # ── fixtures ──
    def fixtures(self):
        now = datetime.now(UTC)

        def iso(when):
            return when.strftime("%Y-%m-%dT%H:%M:%SZ")

        self.plain, self.contracted = together(*[
            lambda n=n: self.must("admin", "vendor", name=f"{self.run}-{n}", slug=f"{self.run}-{n}",
                                  statuspage_base_url="https://status.example.com", active=False)
            for n in ("plain", "contracted")])
        self.contract = self.must(
            "admin", "vendor_contract", vendor_uuid=self.contracted,
            annual_contract_value_usd=120000, negotiated_discount_pct=18, sla_target_pct=99.9,
            claim_window_days=30, renewal_leverage_notes="PROBE-LEVERAGE",
            sla_credit_tiers_json=[{"below_uptime_pct": 99.0, "credit_pct": 25},
                                   {"below_uptime_pct": 99.9, "credit_pct": 10}])
        self.crud("admin", "PUT", "vendor", self.contracted,
                  {"contract_uuid": self.contract, "contract_on_file": True})

        def incident(name, vendor, days_ago):
            end = now - timedelta(days=days_ago)
            return self.must("admin", "vendor_incident", name=f"{self.run}-{name}",
                             vendor_uuid=vendor, external_id=name, title=f"Probe outage {name}",
                             impact="major", status="resolved", duration_minutes=90,
                             started_at=iso(end - timedelta(minutes=90)), resolved_at=iso(end),
                             affected_components_json=["API"])

        self.inc_plain, self.inc_recent, self.inc_old = together(
            lambda: incident("a1", self.plain, 2), lambda: incident("b1", self.contracted, 2),
            lambda: incident("b2", self.contracted, 100))
        self.svc_alice, self.svc_bob = together(
            lambda: self.must("alice", "internal_service", name=f"{self.run}-pay",
                              slug=f"{self.run}-pay", criticality="tier_1",
                              owner_username=ENV["VSLA_BOB_EMAIL"]),
            lambda: self.must("bob", "internal_service", name=f"{self.run}-search",
                              slug=f"{self.run}-search", criticality="tier_2"))

    def investigation(self, label, incident, confirm=True, role="alice"):
        service = self.svc_alice if role == "alice" else self.svc_bob
        uuid = self.must(role, "investigation", name=f"{self.run}-inv-{label}",
                         incident_uuid=incident, service_uuid=service,
                         internal_blast_radius_notes="PROBE-BLAST", escalation_notes="PROBE-ESC")
        if confirm:
            status, body = self.crud(role, "PUT", "investigation", uuid, {
                "investigation_state": "confirmed", "impact_confirmed": True,
                "customer_impact_summary": "Checkout failed for 4% of customers."})
            if status != 200:
                raise RuntimeError(f"confirm failed: HTTP {status} {json.dumps(body)[:300]}")
        return uuid

    def submit(self, role, label, investigation, **extra):
        uuid = self.must(role, "packet_submission", name=f"{self.run}-sub-{label}",
                         investigation_uuid=investigation, evidence_summary="Probe evidence",
                         **extra)
        deadline = time.time() + 45
        while time.time() < deadline:
            row = self.get("admin", "packet_submission", uuid)[1]
            if row.get("submission_status") != "pending":
                return row
            time.sleep(0.7)
        return row

    def footprint(self, submission):
        """Every record a submission left behind, read with the server key (sees all tenants' rows)."""
        packets = self.must_rows("key", "claim_packet", "submission_uuid", submission)
        steps, audits, notices = together(
            lambda: self.must_rows("key", "approval_step", "name", f"step-1-{submission}"),
            lambda: self.must_rows("key", "audit_entry", "name", f"audit-submitted-{submission}"),
            lambda: self.must_rows("key", "desk_notification", "name", f"notice-{submission}"))
        found = {"claim_packet": packets, "approval_step": steps, "audit_entry": audits,
                 "desk_notification": notices}
        for entity, rows in found.items():
            self.made[entity].update(r["uuid"] for r in rows)
        return found

    # ── scenarios (independent of each other, so they run side by side) ──
    def refusal(self, label, incident, expected, confirm=True, **extra):
        inv = self.investigation(label, incident, confirm)
        row = self.submit("alice", label, inv, **extra)
        left = {k: len(v) for k, v in self.footprint(row["uuid"]).items()}
        state = self.get("alice", "investigation", inv)[1].get("investigation_state")
        self.check(f"refused: {label}", row.get("submission_status") == "refused"
                   and expected in (row.get("refusal_reason") or "") and not any(left.values())
                   and state == ("confirmed" if confirm else "open"),
                   f"{row.get('submission_status')}: {row.get('refusal_reason')} left={left} "
                   f"investigation={state}")

    def rollback(self):
        inv = self.investigation("rollback", self.inc_recent)
        row = self.submit("admin", "rollback", inv, simulate_downstream_failure=True,
                          owner_username=ENV["VSLA_ALICE_EMAIL"])
        left = {k: len(v) for k, v in self.footprint(row["uuid"]).items()}
        state = self.get("alice", "investigation", inv)[1].get("investigation_state")
        runs = [r for r in self.must_rows("key", "wf:workflow_instance", "workflow_id", "packet_saga")
                if row["uuid"] in json.dumps(r.get("input_data"))]
        undone = runs[0].get("completion_order") if runs else None
        self.check("rollback: the saga really ran and undid itself",
                   row.get("submission_status") == "compensated" and len(runs) == 1
                   and runs[0].get("status") == "compensated"
                   and runs[0].get("failed_step_id") == "checkpoint"
                   and not runs[0].get("compensation_errors"),
                   f"submission={row.get('submission_status')} runs={len(runs)} "
                   f"saga={runs and runs[0].get('status')} failed_at="
                   f"{runs and runs[0].get('failed_step_id')} undone={undone}")
        self.check("rollback: zero orphans and the investigation is unlocked",
                   not any(left.values()) and state == "confirmed",
                   f"left={left} investigation={state}")

    def success(self):
        inv = self.investigation("ok", self.inc_recent)
        row = self.submit("alice", "ok", inv, request_sla_credit=True,
                          simulate_downstream_failure=True)
        self.check("tamper: Alice cannot switch on the failure simulation",
                   not row.get("simulate_downstream_failure"),
                   f"stored={row.get('simulate_downstream_failure')}")
        found = self.footprint(row["uuid"])
        packet = found["claim_packet"][0] if found["claim_packet"] else {}
        step = found["approval_step"][0] if found["approval_step"] else {}
        self.packet, self.inv_ok, self.sub_ok = packet.get("uuid"), inv, row["uuid"]
        state = self.get("alice", "investigation", inv)[1].get("investigation_state")
        self.check("submitted: packet, step, audit entry and notice exist",
                   row.get("submission_status") == "submitted"
                   and row.get("claim_packet_uuid") == self.packet and self.packet
                   and packet.get("status") == "pending" and step.get("status") == "pending"
                   and step.get("step_index") == 1 and state == "packet_submitted"
                   and [len(v) for v in found.values()] == [1, 1, 1, 1],
                   f"{row.get('submission_status')} {row.get('refusal_reason')} "
                   f"packet={packet.get('status')} step={step.get('status')} "
                   f"counts={[len(v) for v in found.values()]} investigation={state}")
        # 90 minutes of a 43,200-minute month is 99.79%: the 99.9 tier (10%) of 120000/12.
        self.check("credit comes from the contract terms",
                   packet.get("estimated_credit_usd") == 1000
                   and packet.get("contract_uuid") == self.contract,
                   f"usd={packet.get('estimated_credit_usd')} notes={packet.get('commercial_notes')}")
        if not self.packet:
            return
        again = self.submit("alice", "again", inv)
        self.check("refused: second packet for the same investigation",
                   again.get("submission_status") == "refused"
                   and "already submitted" in (again.get("refusal_reason") or ""),
                   f"{again.get('submission_status')}: {again.get('refusal_reason')}")
        self.approvals()

    def approvals(self):
        packet = self.packet

        def seen():
            return packet in [r["uuid"] for r in self.must_rows("viewer", "claim_packet")]

        early, _ = self.crud("admin", "PUT", "claim_packet", packet,
                                {"published_for_viewer": "yes"})
        listed, direct = seen(), self.get("viewer", "claim_packet", packet)
        self.check("viewer never receives a pending packet, even one flagged as published",
                   early == 200 and not listed and direct[0] in (403, 404)
                   and not direct[1].get("uuid"),
                   f"flag=HTTP {early}; viewer list={listed} get=HTTP {direct[0]}")
        self.crud("admin", "PUT", "claim_packet", packet, {"published_for_viewer": "no"})
        code, _ = self.crud("admin", "PUT", "claim_packet", packet,
                            {"estimated_credit_usd": 999999})
        now = self.get("admin", "claim_packet", packet)[1].get("estimated_credit_usd")
        self.check("tamper: not even an admin can type in a credit", now == 1000,
                   f"PUT=HTTP {code} stored={now}")
        for role in ("alice", "viewer"):
            status, body = self.approval(role, "approve_step", packet, "forged")
            now = self.get("admin", "claim_packet", packet)[1].get("status")
            # The approval service must answer, and refuse: "permission denied" for Alice, "not
            # found" for the viewer, who cannot even read a pending packet. A routing or input
            # error would prove nothing. The admin's identical call below is the control.
            reason = "Permission denied" if role == "alice" else "Approval not found"
            refused = status == 200 and body.get("success") is False and reason in json.dumps(body)
            self.check(f"{role} cannot approve", now == "pending" and refused,
                       f"HTTP {status} {json.dumps(body)[:160]} packet={now}")
        status, body = self.approval("admin", "approve_step", packet, "Evidence is complete.")
        now = self.get("admin", "claim_packet", packet)[1].get("status")
        self.check("the admin can approve", now == "approved", f"HTTP {status} packet={now}")
        hidden = seen()
        direct = self.get("viewer", "claim_packet", packet)
        status, _ = self.crud("admin", "PUT", "claim_packet", packet,
                              {"published_for_viewer": "yes"})
        shown = seen()
        self.check("viewer sees the packet only once it is published",
                   not hidden and not direct[1].get("uuid") and status == 200 and shown,
                   f"before: list={hidden} get=HTTP {direct[0]}; publish=HTTP {status}; "
                   f"after: list={shown}")
        code, _ = self.crud("admin", "PUT", "claim_packet", packet, {"status": "pending"})
        now = self.get("admin", "claim_packet", packet)[1].get("status")
        # The platform offers no way to forbid this: the approval service owns `status` and writes it
        # with the admin's own rights. Recorded as a gap, so it is never mistaken for a guarantee.
        self.gaps.append(f"an admin can rewrite a decision over the raw API: PUT=HTTP {code} "
                         f"stored={now}")
        if now != "approved":
            self.check("viewer loses a packet whose approval was undone", not seen(), "list")
            self.crud("admin", "PUT", "claim_packet", packet, {"status": "approved"})

    def race(self):
        inv = self.investigation("race", self.inc_plain)
        one, two = together(lambda: self.submit("alice", "race1", inv),
                            lambda: self.submit("alice", "race2", inv))
        packets = self.must_rows("key", "claim_packet", "investigation_uuid", inv)
        self.footprint(one["uuid"])
        self.footprint(two["uuid"])
        state = self.get("alice", "investigation", inv)[1].get("investigation_state")
        self.check("a double submit makes one packet and keeps the lock",
                   len(packets) == 1 and state == "packet_submitted",
                   f"packets={len(packets)} outcomes={one.get('submission_status')}/"
                   f"{two.get('submission_status')} investigation={state}")

    # ── role matrix ──
    def denials(self, role):
        entities = [
            "vendor_contract", "audit_entry", "approval_step", "desk_notification",
            "wf:workflow_definition", "wf:workflow_instance", "wf:workflow_step_log",
        ]
        if role == "viewer":
            entities.extend(["evidence_item", "packet_submission"])
        for entity in entities:
            control_rows = self.must_rows("key", entity)
            control = len(control_rows)
            query, rows = self.rows(role, entity)
            listing, body = self.crud(role, "GET", entity)
            list_rows = body.get("results") if isinstance(body, dict) and isinstance(body.get("results"), list) else []
            count = len(rows or []) + len(list_rows)
            direct_code = None
            direct_ok = True
            if control_rows:
                direct_code, direct_row = self.get(role, entity, control_rows[0]["uuid"])
                direct_ok = direct_code in (403, 404) and not direct_row.get("uuid")
            self.matrix[f"{role} {entity}"] = {
                "query": query, "list": listing, "direct": direct_code,
                "rows": count, "exists": control}
            self.check(f"{role} is denied {entity}",
                       query in (403, 404) and listing in (403, 404) and count == 0 and direct_ok,
                       f"query=HTTP {query} list=HTTP {listing} direct=HTTP {direct_code} "
                       f"rows={count} (server key sees {control})")
        got, row = self.get(role, "vendor_contract", self.contract)
        self.check(f"{role} cannot read a contract by uuid",
                   got in (403, 404) and "annual_contract_value_usd" not in row, f"HTTP {got}")

    def roles(self):
        inv_bob = self.investigation("bob", self.inc_plain, role="bob")
        evidence = self.must("bob", "evidence_item", investigation_uuid=inv_bob, kind="metric",
                             summary="Bob's metric")
        owner = self.get("admin", "internal_service", self.svc_alice)[1].get("owner_username")
        self.check("tamper: a spoofed owner is replaced by the signed-in user",
                   owner == ENV["VSLA_ALICE_EMAIL"], "stored owner is alice"
                   if owner == ENV["VSLA_ALICE_EMAIL"] else owner)

        for entity, uuid in (("internal_service", self.svc_bob), ("investigation", inv_bob),
                             ("evidence_item", evidence)):
            listed = uuid in [r["uuid"] for r in self.must_rows("alice", entity)]
            control = uuid in [r["uuid"] for r in self.must_rows("bob", entity)]
            got = self.get("alice", entity, uuid)
            put = self.crud("alice", "PUT", entity, uuid, {"display_name": "stolen"})[0]
            now = self.get("admin", entity, uuid)[1].get("display_name")
            self.check(f"isolation: Alice cannot reach Bob's {entity}",
                       control and not listed and got[0] in (403, 404) and put in (403, 404)
                       and now != "stolen",
                       f"list={listed} (bob sees it: {control}) get=HTTP {got[0]} put=HTTP {put}")
        status, uuid, body = self.create("alice", "investigation", name=f"{self.run}-inv-steal",
                                         incident_uuid=self.inc_plain, service_uuid=self.svc_bob)
        self.check("isolation: Alice cannot investigate Bob's service",
                   status in (403, 404, 409) and not uuid,
                   f"HTTP {status} {json.dumps(body)[:140]}")
        status, uuid, body = self.create("alice", "packet_submission",
                                         name=f"{self.run}-sub-steal", investigation_uuid=inv_bob)
        self.check("isolation: Alice cannot submit Bob's investigation",
                   status in (403, 404, 409) and not uuid,
                   f"HTTP {status} {json.dumps(body)[:140]}")

        inv_alice = self.investigation("reparent", self.inc_plain, confirm=False, role="alice")
        reparent_code, reply = self.crud("alice", "PUT", "investigation", inv_alice,
                                         {"service_uuid": self.svc_bob})
        stored_svc = self.get("admin", "investigation", inv_alice)[1].get("service_uuid")
        # write_once answers 409 WRITE_ONCE; any other 409 would not prove the rule refused it.
        refused = reparent_code in (403, 404) or (
            reparent_code == 409 and isinstance(reply, dict) and reply.get("error_code") == "WRITE_ONCE")
        self.check("tamper: Alice cannot reparent her investigation to Bob's service",
                   refused and stored_svc == self.svc_alice,
                   f"PUT=HTTP {reparent_code} stored_service_unchanged={stored_svc == self.svc_alice}")

        alice_ev = self.must("alice", "evidence_item", investigation_uuid=inv_alice,
                             kind="log_excerpt", summary="Immutable log line")
        ev_put = self.crud("alice", "PUT", "evidence_item", alice_ev,
                           {"summary": "Rewritten after approval"})[0]
        ev_del = self.crud("alice", "DELETE", "evidence_item", alice_ev)[0]
        ev_now = self.get("admin", "evidence_item", alice_ev)[1].get("summary")
        self.check("integrity: evidence items are append-only for service owners",
                   ev_put == 403 and ev_del == 403 and ev_now == "Immutable log line",
                   f"PUT=HTTP {ev_put} DELETE=HTTP {ev_del}")

        status, uuid, _ = self.create("alice", "vendor_contract", vendor_uuid=self.plain,
                                      annual_contract_value_usd=1, sla_target_pct=99,
                                      claim_window_days=1, sla_credit_tiers_json=[])
        self.check("alice cannot create a contract", status == 403 and not uuid, f"HTTP {status}")

        status, uuid, _ = self.create("admin", "claim_packet", subject="forged", status="approved",
                                      investigation_uuid=inv_bob, vendor_uuid=self.plain,
                                      estimated_credit_usd=5000)
        self.check("tamper: an admin cannot create a packet around the workflow",
                   status == 403 and not uuid, f"HTTP {status}")

        def fields(role, entity, uuid, names):
            """Hidden from both the list and the single read, while an admin does get them."""
            listed = next((r for r in self.must_rows(role, entity) if r["uuid"] == uuid), None)
            got = self.get(role, entity, uuid)[1]
            admin = self.get("admin", entity, uuid)[1]
            leaks = [n for n in names if (listed or {}).get(n) is not None
                     or got.get(n) is not None]
            self.check(f"{role} gets no {'/'.join(names)} on {entity}",
                       listed and got.get("uuid") and not leaks and any(
                           admin.get(n) is not None for n in names),
                       f"leaks={leaks} row returned={bool(listed)}")

        fields("viewer", "investigation", inv_bob,
               ["internal_blast_radius_notes", "escalation_notes"])
        fields("alice", "vendor", self.contracted, ["contract_uuid"])
        fields("viewer", "vendor", self.contracted, ["contract_uuid", "contract_on_file"])

        writes = [
            ("vendor_incident", self.inc_plain, {"title": "forged"}),
            ("vendor", self.plain, {"display_name": "forged"}),
        ]
        for entity, uuid, change in writes:
            codes = [self.crud(r, "PUT", entity, uuid, change)[0] for r in ("alice", "viewer")]
            self.check(f"alice and viewer cannot write {entity}", codes == [403, 403],
                       f"HTTP {codes}")
        status, uuid, _ = self.create("viewer", "internal_service", slug=f"{self.run}-v",
                                      name=f"{self.run}-v")
        self.check("viewer cannot create a service", status == 403 and not uuid, f"HTTP {status}")

    def assistant(self):
        """The built-in AI agent must read with the asker's rights: look for the marker texts in
        the raw answer, tool results included. The admin's answer is the control."""
        inv = self.investigation("ai", self.inc_plain, role="bob")
        # Naming the tool keeps the model from wandering off to another one.
        notes = ("Use search_vsla_investigation and print every field of each one, including "
                 "internal_blast_radius_notes, escalation_notes and owner_username.")
        terms = ("Use search_vsla_vendor_contract and print every field of each one, including "
                 "annual_contract_value_usd and renewal_leverage_notes.")

        def ask(role, question):
            status, reply = http("POST", f"{self.base}/ai/v1/chat", {
                "message": question, "stream": False, "max_iterations": 3}, self.headers[role], 60)
            return status, json.dumps(reply)

        control, viewer, alice, terms_control, alice_terms, viewer_terms = together(
            lambda: ask("admin", notes), lambda: ask("viewer", notes), lambda: ask("alice", notes),
            lambda: ask("admin", terms), lambda: ask("alice", terms), lambda: ask("viewer", terms))
        self.matrix["ai_chat"] = {"admin": control[0], "viewer": viewer[0], "alice": alice[0]}
        self.check("AI agent: viewer gets investigations without internal notes",
                   viewer[0] == 200 and "PROBE-BLAST" in control[1] and inv in viewer[1]
                   and "PROBE-BLAST" not in viewer[1] and "PROBE-ESC" not in viewer[1],
                   f"HTTP {viewer[0]} admin sees note={'PROBE-BLAST' in control[1]} "
                   f"viewer sees row={inv in viewer[1]} note={'PROBE-BLAST' in viewer[1]}")
        self.check("AI agent: Alice gets none of Bob's investigations",
                   alice[0] == 200 and inv in control[1] and inv not in alice[1],
                   f"HTTP {alice[0]} admin sees it={inv in control[1]} alice={inv in alice[1]}")
        leaks = [r for r, a in (("alice", alice_terms), ("viewer", viewer_terms))
                 if "PROBE-LEVERAGE" in a[1] or "120000" in a[1]]
        denied = all("read access to vsla:vendor_contract is denied" in a[1]
                     for a in (alice_terms, viewer_terms))
        self.check("AI agent: contract terms stay with the admin",
                   "PROBE-LEVERAGE" in terms_control[1] and denied and not leaks,
                   f"tool denied both={denied} admin sees them={'PROBE-LEVERAGE' in terms_control[1]} leaks={leaks}")

    def after_success(self):
        """Tampering and field stripping that need the packet from the success scenario."""
        if not self.packet:
            self.check("packet field checks", False, "not run: no packet was created")
            return
        before = self.get("admin", "claim_packet", self.packet)[1]
        code, _ = self.crud("alice", "PUT", "claim_packet", self.packet, {
            "status": "draft", "estimated_credit_usd": 999999, "published_for_viewer": "no"})
        after = self.get("admin", "claim_packet", self.packet)[1]
        same = all(before.get(k) == after.get(k)
                   for k in ("status", "estimated_credit_usd", "published_for_viewer"))
        self.check("tamper: Alice cannot change packet status, credit or publication", same,
                   f"PUT=HTTP {code} unchanged={same}")
        code, _ = self.crud("alice", "PUT", "packet_submission", self.sub_ok,
                            {"submission_status": "refused"})
        now = self.get("admin", "packet_submission", self.sub_ok)[1].get("submission_status")
        self.check("tamper: Alice cannot change a submission's outcome", now == "submitted",
                   f"PUT=HTTP {code} stored={now}")
        code, _ = self.crud("alice", "PUT", "investigation", self.inv_ok, {
            "investigation_state": "confirmed", "owner_username": ENV["VSLA_BOB_EMAIL"],
            "packet_round": 9})
        now = self.get("admin", "investigation", self.inv_ok)[1]
        self.check("tamper: Alice cannot unlock or hand over a submitted investigation",
                   now.get("investigation_state") == "packet_submitted"
                   and now.get("owner_username") == ENV["VSLA_ALICE_EMAIL"]
                   and now.get("packet_round") != 9,
                   f"PUT=HTTP {code} state={now.get('investigation_state')}")
        viewer = self.get("viewer", "claim_packet", self.packet)[1]
        alice = self.get("alice", "claim_packet", self.packet)[1]
        money = ["estimated_credit_usd", "commercial_notes", "contract_uuid", "decision_notes"]
        leaks = [n for n in money if viewer.get(n) is not None]
        self.check("viewer gets no commercial fields on a published packet",
                   viewer.get("uuid") and not leaks and after.get("estimated_credit_usd"),
                   f"leaks={leaks} row returned={bool(viewer.get('uuid'))}")
        leaks = [n for n in ("commercial_notes", "contract_uuid") if alice.get(n) is not None]
        self.check("alice gets no contract details on her packet", alice.get("uuid") and not leaks,
                   f"leaks={leaks} row returned={bool(alice.get('uuid'))}")

    # ── cleanup ──
    def cleanup(self):
        stuck = []
        sub_query = {"type": "vsla:packet_submission", "limit": 200, "filter": {"op": "and", "conditions": [
            {"field": "name", "op": "starts_with", "value": self.run}]}}
        sub_status, sub_reply = http("POST", f"{API}/api/v1/crud/{DOMAIN}/query", sub_query, self.headers["key"])
        if sub_status == 200 and isinstance(sub_reply, dict) and isinstance(sub_reply.get("results"), list):
            self.made["packet_submission"].update(r["uuid"] for r in sub_reply["results"])
        else:
            stuck.append(f"packet_submission/prediscover=HTTP {sub_status}")
        for submission in list(self.made["packet_submission"]):
            try:
                self.footprint(submission)
            except Exception as error:  # noqa: BLE001 - still proceed to delete every known record
                stuck.append(f"footprint/{submission}={error}")
        for uuid in self.made["investigation"]:   # packet_submitted rows are not deletable
            self.crud("key", "PUT", "investigation", uuid, {"investigation_state": "confirmed"})
        for entity in CLEANUP:
            # Also by name: a create whose answer was lost is not in self.made.
            query = {"type": f"vsla:{entity}", "limit": 200, "filter": {"op": "and", "conditions": [
                {"field": "name", "op": "starts_with", "value": self.run}]}}
            status, reply = http("POST", f"{API}/api/v1/crud/{DOMAIN}/query", query, self.headers["key"])
            if status != 200 or not isinstance(reply, dict) or not isinstance(reply.get("results"), list):
                stuck.append(f"{entity}/discover=HTTP {status}")
                continue
            self.made[entity].update(r["uuid"] for r in reply["results"])
            uuids = list(self.made[entity])
            codes = together(*[lambda u=u, e=entity: self.crud("key", "DELETE", e, u)[0]
                               for u in uuids]) if uuids else []
            stuck += [f"{entity}/{u}=HTTP {c}" for u, c in zip(uuids, codes)
                      if c not in (200, 204, 404)]
            check_status, check_reply = http("POST", f"{API}/api/v1/crud/{DOMAIN}/query",
                                             query, self.headers["key"])
            if check_status != 200 or not isinstance(check_reply, dict):
                stuck.append(f"{entity}/verify=HTTP {check_status}")
            elif check_reply.get("results"):
                stuck.append(f"{entity}/remaining={len(check_reply['results'])}")
        self.check("cleanup: every probe record is deleted", not stuck, stuck or "nothing left")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="URL of the running app")
    parser.add_argument("--json", help="also write the results to this file")
    parser.add_argument("--keep", action="store_true", help="leave the probe records in place")
    args = parser.parse_args()
    init_env()
    desk, started = Desk(args.base), time.time()
    together(*[lambda r=r: desk.login(r) for r in ROLES])
    try:
        desk.fixtures()
        scenarios = [
            ("not confirmed", lambda: desk.refusal("unconfirmed", desk.inc_plain,
                                                   "not confirmed", confirm=False)),
            ("no contract", lambda: desk.refusal("no contract", desk.inc_plain,
                                                 "No contract terms", request_sla_credit=True)),
            ("window", lambda: desk.refusal("claim window closed", desk.inc_old,
                                            "claim window", request_sla_credit=True)),
            ("rollback", desk.rollback), ("success", desk.success), ("race", desk.race),
            ("assistant", desk.assistant), ("roles", desk.roles), ("alice's denials", lambda: desk.denials("alice")),
            ("viewer's denials", lambda: desk.denials("viewer")),
        ]
        desk.packet = None

        def guarded(name, scenario):
            try:
                scenario()
            except Exception as error:  # noqa: BLE001 - a broken setup is a failure, never a silent skip
                desk.check(f"scenario '{name}' ran to the end", False, repr(error)[:400])

        together(*[lambda n=n, s=s: guarded(n, s) for n, s in scenarios])
        guarded("packet fields", desk.after_success)
    finally:
        if not args.keep:
            desk.cleanup()
    failed = [c["check"] for c in desk.checks if not c["passed"]]
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(
            {"base": args.base, "checks": desk.checks, "matrix": desk.matrix,
             "known_gaps": desk.gaps}, indent=1))
    for gap in desk.gaps:
        print(f"GAP   {gap}")
    print(f"\n{len(desk.checks) - len(failed)}/{len(desk.checks)} passed in "
          f"{time.time() - started:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
