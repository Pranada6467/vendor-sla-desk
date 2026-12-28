# Vendor Incident Investigation & SLA Evidence Desk

Multi-tenant vendor outage investigation and SLA evidence application built on [Supero](https://supero.dev) and live Statuspage v2 incident feeds (GitHub, Cloudflare, OpenAI, Claude, Vercel, Snowflake).

## Verification loop

This repo follows Lauren Tan's (`poteto`) `pstack` engineering workflow:

1. **Local and CI parity:** Run `./scripts/check.sh` locally; GitHub Actions runs the exact same script on every push and pull request.
2. **Structural guardrails:** `scripts/check_invariants.py` enforces lean `AGENTS.md` prose, secret hygiene, and Supero free-tier and role constraints.
3. **Decision trail:** Long or iterative runs append checkpoints to `.audit/decisions.tsv` via `./scripts/log_decision.sh`.
4. **Live verification skill:** Generated via `/create-verification-skill` once the Supero app boots and proven end-to-end against raw API responses and the built-in AI Data Agent.

## Local checks

```bash
cp .env.example .env
./scripts/check.sh
```
