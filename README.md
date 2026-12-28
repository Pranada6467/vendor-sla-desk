# Vendor Incident Investigation & SLA Evidence Desk

When a vendor such as GitHub or Cloudflare has an outage, engineers fight the fire and the window for
claiming an SLA credit can pass unnoticed. This app turns the vendor's public incident into reviewed
evidence, built on [Supero](https://supero.dev).

- **Live incident feeds:** Statuspage v2 data from GitHub, Cloudflare, OpenAI, Claude, Vercel and Snowflake.
- **Three roles:** an admin holds contracts and decides packets; a service owner (`tenant_user`) confirms
  impact on their own services and adds evidence; a `viewer` sees approved, published packets without
  credits, contract terms or internal notes. The rules are enforced by the API, not by hiding buttons.
- **No credit without a contract:** a dollar estimate appears only when an admin has entered that
  vendor's contract terms. It covers one incident over a 30-day month, so a vendor may calculate differently.
- **Refuse early, roll back fully:** a gate workflow refuses a request that cannot succeed before writing
  anything. The saga behind it has seven compensating writes, and a late failure undoes all of them.

## Demo & Live Verification Status

**Walkthrough video:** [Add walkthrough video link here]

| Item | Status |
|---|---|
| Published bundle | Version 7, `59ee452e-9a1b-4259-965b-28f0ed5354e3` |
| Live probe (`scripts/verify_live.py`, local server against the live Supero project) | **58/60 pass.** The 2 failures are one platform access-control behaviour seen for two roles, reported to Supero privately. The assertions stay as written. |
| Data in the live project | 150 synced real incidents across 6 vendors |
| Cloud preview | Not redeployed for v7. Supero's `trial` `power` meter blocks further deploys (`over limit (5360.0+200.0 > 5000), policy=block`). Version 2 was the last one run on a public preview. |

## Run Locally

Needs Python 3.11+, Node (for the syntax check) and a Supero project.

```bash
cp .env.example .env                  # then fill in the values
./run.sh --server-only --port 5648    # creates .venv and runs from a temporary copy
./scripts/sync_statuspage.py --dry-run
./scripts/check.sh                    # the same checks CI runs
```

On a new project, first run `./run.sh --setup-only --no-interactive --skip-tests --apply-workflows --live`.

## How It Is Built

| File | What it holds |
|---|---|
| `schemas.py` | 11 record types in the `vsla` namespace |
| `setup.py` | Vendors, one access rule per role and record type, and two workflows |
| `config.py` | App name and demo accounts (passwords come from `.env`) |
| `ui/app.js` | The whole interface |
| `scripts/sync_statuspage.py` | Zero-dependency Statuspage v2 live feed sync and parity checker |
| `scripts/verify_live.py` | Live raw-HTTP RBAC, saga, and AI-chat verification probe |
| `docs/PLATFORM_DX_AND_COMPETITOR_NOTES.md` | Empirical `trial` vs. paid analysis, competitor comparisons, and verified Supero findings |

Creating a `packet_submission` starts `packet_gate`, which refuses a request that cannot succeed before downstream writes. It then runs `packet_saga` (nine declared steps: seven compensating writes, one transform, and a final checkpoint), where every write has its own undo, and records how that ended. A credit is computed only from a `vendor_contract` an admin entered.

## Known Limits

- An admin can rewrite a packet's `status` through the raw API. Making it read-only breaks approval
  on this platform, because the approval service writes with the admin's own rights.
- `validations` are not evaluated on record types that extend a platform service, so `ClaimPacket` relies
  on access rules instead.
- `build_audit` reports three critical findings, which stop `build_go_live` until each is acknowledged:
  - `AUTHZ-01` and `FLOW-01` on `investigation_state`: a service owner confirms impact on their own
    service by design. `state_rules` keep `packet_submitted` for the workflow and reopening for admins.
  - `AUTHZ-01` on `request_sla_credit`: this is a yes/no request, not an amount.
- Supero's own test tools cannot cover the workflow. `build_e2e_test` only signs in with passwords
  written into `config.py`, which this repo forbids, and `build_verify` event tests skip any workflow that
  calls the approval or notification service. `scripts/verify_live.py` covers both.
- The workflow engine has no `all`, `reduce` or `length`, and saving a workflow does not reject them; the
  run fails instead. Credit tiers are therefore checked slot by slot. A `null` entry in the stored list
  is ignored (it cannot raise a credit), and `tests/test_packet_gate_logic.py` fails on any operator the
  engine does not run.
- If the gate workflow itself errors, the submission stays `pending` and nothing else is written.

## Engineering Workflow

This repo follows Lauren Tan's (`poteto`) `pstack` engineering workflow:

1. **Local and CI parity:** Run `./scripts/check.sh` locally; GitHub Actions runs the exact same script on pushes to `main` and pull requests.
2. **Structural guardrails:** `scripts/check_invariants.py` enforces lean `AGENTS.md` prose, secret hygiene, and Supero free-tier and role constraints.
3. **Decision trail:** Long or iterative runs append checkpoints to `.audit/decisions.tsv` via `./scripts/log_decision.sh`.
4. **Live verification skill:** `.claude/skills/verify/SKILL.md` (copied to `.agents/skills/verify/`) runs `scripts/verify_live.py` against a running app: raw API responses for every role, the saga rollback, and the built-in AI Data Agent.
