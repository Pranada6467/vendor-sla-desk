# Agent instructions

This repo is the **Vendor Incident Investigation & SLA Evidence Desk** built on Supero (`api.supero.dev`) and live Statuspage v2 incident feeds.

## Verification command

Run the exact check CI runs before every commit:

```bash
./scripts/check.sh
```

Once the Supero app boots, generate and prove the project verification skill at `.claude/skills/verify/SKILL.md` (and `.agents/skills/verify/SKILL.md` for Antigravity) via `/create-verification-skill`. Never leave an unexecuted verification skill in the repo.

## Guardrails

- Never compute or display SLA dollar credits unless an admin has entered explicit vendor contract terms.
- Verify tenant isolation, owner scoping (`$user.name` / `$user.email`), `hidden_fields`, `readonly_fields`, and the built-in AI Data Agent against raw HTTP JSON responses, never UI visibility alone.
- Validate predictable denials before mutating records. Use `on_error: "compensate"` sagas only for real multi-step writes that can partially fail.
- Never weaken a test, invariant, or verification journey to make it pass.
- Give concurrent file-writing agents separate git worktrees (`git worktree add`). Never rely on prose file-fencing.
- Log loop iterations with `./scripts/log_decision.sh <phase> <decision> <why> <evidence> <result>`.

## Rule table (`/correct`)

| Rule | Enforcer |
|---|---|
| Keep `AGENTS.md` under 80 lines (no text debt) | `scripts/check_invariants.py` |
| Keep `CLAUDE.md` linked to `@AGENTS.md` | `scripts/check_invariants.py` |
| Gitignore `.env`, `decisions.tsv`, `.audit/`, `todo.md`, `.verify-artifacts/` | `scripts/check_invariants.py` |
| Never commit secret token patterns in `.env.example` | `scripts/check_invariants.py` |
| Stay within Supero free-tier cap (<= 20 schemas) and fixed tenant roles | `scripts/check_invariants.py` (auto-activates when `schemas.py`/`setup.py` exist) |
| Run identical checks locally and in CI | `scripts/check.sh` + `.github/workflows/ci.yml` |
