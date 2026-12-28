# Vendor Incident Investigation & SLA Evidence Desk

Vendor outage investigation and SLA evidence application built on [Supero](https://supero.dev) (`trial` single-tenant workspace) and live Statuspage v2 incident feeds (GitHub, Cloudflare, OpenAI, Claude, Vercel, Snowflake).

## Verification loop

This repo follows Lauren Tan's (`poteto`) `pstack` engineering workflow:

1. **Local and CI parity:** Run `./scripts/check.sh` locally; GitHub Actions runs the exact same script on pushes to `main` and pull requests.
2. **Structural guardrails:** `scripts/check_invariants.py` enforces lean `AGENTS.md` prose, secret hygiene, and Supero free-tier and role constraints.
3. **Decision trail:** Long or iterative runs append checkpoints to `.audit/decisions.tsv` via `./scripts/log_decision.sh`.
4. **Live verification skill:** `.claude/skills/verify/SKILL.md` (copied to `.agents/skills/verify/`) runs `scripts/verify_live.py` against a running app: raw API responses for every role, the saga rollback, and the built-in AI Data Agent.

## Local checks

```bash
cp .env.example .env
./scripts/check.sh
```

## How it is built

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

## Known limits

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
