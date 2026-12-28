# Supero Platform DX Report, Trial vs. Paid Gaps, and Competitor Analysis

This document records empirical observations from building, deploying, and testing the **Vendor Incident Investigation & SLA Evidence Desk** (`vendor-sla-desk`, namespace `vsla`) on Supero's `trial` plan (`api.supero.dev`, MCP server `v2.1.0`), alongside architectural comparisons with incident-management and backend platforms.

Supero evidence comes from two sources: raw HTTP responses recorded by `scripts/verify_live.py` (58/60 passing; the 2 failures are assertions deliberately left as written, on a platform behaviour kept for private disclosure to Supero) and Supero's MCP build tools (`build_validate`, `build_doctor`, `build_audit`, `build_publish`, `build_deploy`, `build_e2e_test`). Commercial platform comparisons are architectural and cite official documentation where referenced.

---

## 1. Empirical `trial` Plan Matrix (Raw HTTP Findings)

`build_whoami` reported `plan: trial`, `advanced_rbac: false`, `multi_tenancy: 0`, `ai_agent: false`, `can_go_live: false`, `can_deploy_cloud: true`, and `scheduler: unavailable`. We tested each capability directly via raw HTTP using real `tenant_admin`, `tenant_user` (Alice and Bob), and `viewer` accounts.

| Capability | Reported `trial` Flag | Observed Runtime Behavior | Verification Source |
|---|---|---|---|
| `hidden_fields` redaction | `advanced_rbac: false` | **Enforced.** Stripped from list, query, and GET JSON for `viewer` and `tenant_user`. | `scripts/verify_live.py` |
| `readonly_fields` lock | `advanced_rbac: false` | **Enforced.** `PUT` returns `403 READONLY_FIELDS`; create overwrites spoofed `owner_username` and drops `simulate_downstream_failure`. | `scripts/verify_live.py` |
| Owner scoping (`$user.name`) | `advanced_rbac: false` | **Enforced.** Alice cannot list, GET (`404`), PUT (`404`), or parent-link (`409 PARENT_NOT_FOUND`) Bob's rows. | `scripts/verify_live.py` |
| Entity denial (`vendor_contract`, `wf:*`, `audit_entry`, `approval_step`, `desk_notification`, plus `evidence_item` and `packet_submission` for `viewer`) | `advanced_rbac: false` | **Enforced across app entities (`403`/`404`, 0 rows).** One platform-level access observation was mitigated via payload field hiding and withheld for private disclosure to Supero. | `scripts/verify_live.py` |
| Built-in AI Data Chat (`aiChatStream`) | `ai_agent: false` | **Returned `HTTP 200`.** Tested prompts returned no protected contract terms, internal blast-radius markers, or other owners' records. | `scripts/verify_live.py` |
| Multi-tenant boundary | `multi_tenancy: 0` | Single-tenant workspace used for this build; a tenant-boundary observation from testing was shared privately with Supero. | Reported privately |
| Compensating saga (`on_error: "compensate"`) | Available | **Enforced.** Forced failure at the final checkpoint reversed all 7 compensating writes to `compensated` with 0 orphan records and investigation restored to `confirmed`. Concurrent double submit produced 1 packet (`submitted` + `compensated`). | `scripts/verify_live.py` |
| Preview hosting | `can_go_live: false` | **~30-minute ephemeral preview TTL.** Redeploying v3 later hit the `trial` `power` meter hard block (`over limit (5360.0+200.0 > 5000), policy=block`) after iterative builds and one stalled `launching` deploy. | `build_deploy` |
| Background scheduler | `scheduler: unavailable` | **Unavailable.** Live Statuspage sync runs via admin browser CORS fetch or `scripts/sync_statuspage.py`. | `build_list_capabilities` |

---

## 2. Observed `trial` Scope vs. Paid Supero / Platform Improvements

| Area | Running Today on Supero `trial` | Potential Upgrades on Paid Supero or Future Platform Features | Architectural Comparison with Existing Products |
|---|---|---|---|
| **Incident Board & Hosting** | 6 live Statuspage v2 vendors (150 synced real incidents), impact/component badges, active vs. resolved views, ~30-min ephemeral preview | Permanent live cloud deployment (`can_go_live`), custom domain, scheduled historical snapshots for multi-month uptime and MTTR charts | **StatusGator** (`statusgator.com`): unified status boards, SLA Monitor, Early Warning Signals. **IsDown** (`isdown.app`): component-filtered vendor status monitoring. **incident.io** (`incident.io`): active vs. triage vs. resolved incident queues |
| **Live Feed Sync & Onboarding** | Browser live CORS sync (all 6 feeds return `Access-Control-Allow-Origin: *`), custom Statuspage URL input, and `scripts/sync_statuspage.py` handling OpenAI/Snowflake/Vercel quirks | Native scheduled polling triggers and server-side outbound HTTP GET workflow steps (removes browser CORS reliance and manual sync scripts), plus outbound Slack/PagerDuty alerts | **StatusGator / IsDown:** managed background pollers. **OpenStatus** (`github.com/openstatusHQ/openstatus`, AGPL-3.0): synthetic multi-region probes and monitoring-as-code |
| **SRE Impact Triage & Service Catalog** | Owner-scoped `InternalService` catalog (`tier_1`/`2`/`3`), `Investigation` state rules (`open` -> `confirmed` -> `packet_submitted`), typed `EvidenceItem` timeline, internal vs. customer notes | Slack/webhook triggers to capture incident evidence directly, multi-vendor dependency graphs, custom in-app `agents.py` assistants | **incident.io** & **Rootly** (`rootly.com`): Service Catalog ownership graphs, Slack-native timeline capture, automated postmortem drafting |
| **Vendor Contracts & SLA Evidence** | Strictly admin-only `VendorContract` entity, up to 4 SLA credit tiers, claim-window enforcement, explicit single-incident 30-day (`43,200 min`) uptime formula, zero dollar credits shown without an explicit contract | Scheduled claim-deadline and renewal-notice reminders, cumulative calendar-month multi-incident SLA rollups, server-side validation of tier JSON schedules | **StatusGator SLA Monitor:** uptime tracking vs. targets. **Vendr** (`vendr.com`): SaaS renewal management and commercial benchmarking |
| **Customer / Auditor Reliability Portal** | Read-only `viewer` portal, `vendor_contract` / `evidence_item` / `packet_submission` denied, `claim_packet` filtered to `approved` + `published_for_viewer == "yes"`, commercial & internal notes stripped at API | Custom trust domain, NDA/SSO access gating, verified multi-tenant customer isolation | **SafeBase** & **Vanta Trust Center** (`vanta.com`): public vs. NDA-gated visibility tiers, subprocessor registries, watermarked evidence sharing |
| **Evidence Packets & Rollback Saga** | Split `packet_gate` (early refusal before downstream writes) + `packet_saga` (9 declared steps: 7 compensating writes, 1 transform, 1 final checkpoint), manual `notification_uuid` undo, double-submit protection | Outbound email/Slack/vendor-portal delivery, multi-approver chains (`total_steps > 1`), SIEM audit streaming, working `validations` on service-extended schemas | **incident.io / Rootly:** enterprise audit exports. **Temporal** (`temporal.io`): code-first durable execution and deterministic replay sagas |

### Backend Platform Architectural Comparison

| Capability | Supero (`trial` -> Paid) | Supabase (`supabase.com`) | Convex (`convex.dev`) | Temporal (`temporal.io`) | Retool / Appsmith |
|---|---|---|---|---|---|
| **Free hosting model** | ~30-min ephemeral previews (`can_go_live: false`) | Persistent free projects (pause after inactivity) | Persistent free dev/prod tiers | Self-hosted OSS (MIT) or consumption Cloud | Persistent free cloud tiers (seat-capped); Appsmith self-hosted OSS |
| **Field-level access control** | **Declarative `hidden_fields` + `readonly_fields` enforced by API runtime** (observed working on `trial`) | Native Postgres [column-level privileges](https://supabase.com/docs/guides/database/postgres/column-level-security) exist (requires explicit column lists rather than `SELECT *`, or views/RPCs for ergonomic partial reads) | Imperative TypeScript field filtering inside queries/mutations | N/A (workflow engine only) | App-layer query logic; granular RBAC on paid tiers |
| **Compensating sagas** | **Declarative `on_error: "compensate"` built into runtime** (7 compensating writes proven) | Manual across services (Postgres ACID covers single-DB writes) | Single-DB serializable OCC transactions; cross-service sagas manual | Durable code-first sagas with event-history replay | Manual error branches in JS workflow blocks |
| **Built-in RBAC AI chat** | **Native `aiChatStream` honoring role + `hidden_fields`** (observed working on `trial`) | External LLM / MCP integration requiring strict `NOBYPASSRLS` and column/view discipline | Custom LLM integration inside Node Actions | Durable LLM Activities, no data RBAC store | Builder AI blocks rather than tenant-scoped end-user data chat |
| **Scheduler / HTTP GET / Unique constraints** | Scheduler unavailable on `trial`; no `http` GET workflow step; no schema unique index | `pg_cron`, Edge Functions / `pg_net`, native Postgres `UNIQUE` indexes | Native `crons.ts`, Node Actions `fetch()`, indexed OCC mutations | Native Schedules, arbitrary Activities, `WorkflowIdReusePolicy` | Cron triggers and REST blocks (tier-dependent) |

**Platform takeaway:** Supero's clearest differentiator is combining **declarative field-level redaction, owner row scoping, compensating sagas, and RBAC-bounded AI chat** in one runtime without custom backend glue. The sharpest evaluation friction on `trial` is the **~30-minute preview TTL**, mismatches between reported plan capability flags (`advanced_rbac: false`, `ai_agent: false`, `multi_tenancy: 0`) and actual runtime behavior, and missing workflow/schema primitives (outbound HTTP GET, unique attribute constraints, scheduler).

---

## 3. Verified Supero Platform, Workflow, Build-Tool & SDK Findings

Every item below was reproduced directly during this build on `api.supero.dev` / MCP `v2.1.0`.

### Top 5 Highest-Impact Findings (Ranked)
1. **Access-control behaviour** found by raw HTTP testing, withheld for private disclosure to Supero (item 2).
2. **Unsupported JsonLogic operators are accepted on save and fail at run time**, leaving the record `pending` (item 7).
3. **A read-only `status` makes `approve_step` report success while the packet stays pending** (item 3).
4. **`validations` and the base `status` enum are ignored on extended schemas** (item 4).
5. **The built-in undo for `send_notification` maps a field that does not exist**, so compensation needs a hand-written step (item 1).

### Correctness & Security
1. **`send_notification` built-in undo maps a nonexistent field:** Automatic compensation maps `notification_id`, which neither `send_notification` nor `archive_notification` defines. Workaround: manual compensate block passing `{{step.output.record_uuid}}` as `notification_uuid` plus `extending_schema`.
2. **Authorization-boundary observations (private disclosure):** Two platform access-control observations found during raw HTTP testing are withheld from this public repository for private disclosure to Supero.
3. **Read-only `status` silently breaks `approve_step`:** Marking `claim_packet.status` read-only causes `approve_step` (which executes with the admin's permissions) to report success while leaving the packet `pending`. Workaround: keep `status` writable by `tenant_admin`, leaving a documented raw-API gap.
4. **`validations` and base `status` enum are ignored on extended schemas:** On `claim_packet` (extending `approval:base_approval`), custom `validations` did not execute and sending `status: "banana"` returned `HTTP 201`.
5. **Boolean literals in `read_condition` match zero rows:** The SDK accepts boolean `read_condition` predicates, but queries match zero rows at runtime. Workaround: store `published_for_viewer` as `"yes"` / `"no"`.
6. **Plan capability flags disagree with runtime enforcement:** `build_whoami` reports `advanced_rbac: false` and `ai_agent: false` on `trial`, yet field redaction, owner scoping, and built-in AI chat functioned at runtime.

### Workflows & Sagas
7. **Saving a workflow does not check its JsonLogic operators:** `reduce` was saved without complaint, then every run failed at that step with `value_expr_error: !!: unsupported operator 'reduce'`, and the triggering record stayed `pending`. `all`, `map` and `some` are also absent from SDK 3.7.82's `SUPPORTED_OPERATORS`. Unit tests with a home-made evaluator did not catch it.
8. **Workflow edits are skipped on normal setup runs:** Standard setup reports workflow diffs without saving them and advises bumping the version; applying changes actually requires `--apply-workflows --live`.
9. **Nested `run_workflow` fails with `unverifiable_ref` on unknown IDs:** Passing an optional/unknown UUID into a child workflow input triggers static refusal before execution.
10. **Empty `record_uuid` returns a misleading error:** A CRUD read step with an empty UUID fails the workflow with `"Unsupported CRUD op: read"` instead of a missing-ID error.
11. **`kind: "manual"` on an undo step halts the entire rollback:** Using `"kind": "manual"` stops reverse compensation instead of skipping cleanly; `"kind": "automatic"` is required on every undo step.

### Build & Verification Tools (MCP)
12. **`build_validate` rejects valid `state_rules` on base-owned `status` (`SR-BASE-OWNED`)** even though those rules enforce at runtime.
13. **`build_audit` reports false-positive criticals that block `build_go_live`:** It ignores existing `state_rules` on `investigation_state` (`AUTHZ-01`, `FLOW-01`) and flags boolean `request_sla_credit` as a monetary field (`AUTHZ-01`) based on field name substring matching.
14. **`build_doctor` and `build_e2e_test` miss variable-referenced workflows:** When `WORKFLOW_DEFINITIONS = [PACKET_SAGA, PACKET_GATE]` references module constants, both report `"this app has NO workflows"`.
15. **`build_doctor` raises false-positive `CREATE-01`** for fields that `ui/app.js` already populates.
16. **`build_e2e_test` and `build_smoke_test` login require literal passwords in `config.py`:** Loading demo passwords safely via `os.getenv` causes both tools to fail (and `build_e2e_test`'s UI suite failed with `"browser tooling missing"`).
17. **`build_publish` false-positive secret warning:** Warns that the bundle `"holds seed passwords"` when `config.py` only calls `os.getenv(...)`.
18. **`build_deploy` can stall in `launching` with no error, and iterative trial deploys hit a `power` meter cap:** First v2 launch stalled for 10 minutes before a retry succeeded; attempting to deploy v3 was then hard-blocked by `over limit (5360.0+200.0 > 5000), policy=block` on meter `power`, with no warning shown earlier in `build_whoami`.
19. **`schema_list_project(include_content=false)` returns blank schema names.**
20. **OAuth browser flow (`https://mcp.supero.dev/mcp`) from Claude Code CLI** returned a generic `"Something went wrong"` screen with no diagnostic detail; switching to `https://api.supero.dev/mcp/v1/messages` with `X-API-Key` connected immediately.
21. **`build_plan` domain misclassification:** Matched on the word `"claim"` and classified an SRE vendor-outage desk as Insurance / Claims (suggesting Policy, Quote, and Payout screens).

### SDK & Runtime Ergonomics
22. **`SUPERO_SCHEMA_MODE=replace` is ignored, and `text` is stored as `string`**, causing repeat setup runs to report spurious breaking schema changes.
23. **`client.isAdmin()` returns `false` for a `tenant_admin` with explicit `PolicyRule` entries**, requiring explicit role checks in `ui/app.js`.
24. **Setup overwrites repo files (`CLAUDE.md`, `README.md`) and mutates `.env`**, requiring running local setup from an isolated temp copy (`mktemp -d`, now automated in `run.sh`). `readonly_fields` also strips fields on `create` as well as `update` (requiring schema `write_once` for create-only foreign keys like `incident_uuid`/`service_uuid`), `services/execute` returns `422` unless both `domain` and `project_uuid` are duplicated in the JSON body, timestamps normalize differently (`.515000` vs. `.515Z`) across reads, and the local dev proxy intermittently returns `502` or times out.
25. **`AIChatPanel` browser storage is not scoped to the signed-in user or cleared on `client.logout()`:** Cached AI chat messages and session IDs survive sign-out in browser `localStorage` and reappear for the next user on the same browser. Workaround: `ui/app.js` wipes cached AI chat storage on sign-out, session expiry, and user change, keys the inline panel by user identity, and provides a manual Clear chat button.
