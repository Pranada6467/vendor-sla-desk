---
name: verify
description: Prove the SLA Evidence Desk still works against a running app (local or preview) by reading raw JSON as every role. Use after changing schemas.py, setup.py, config.py or ui/app.js, and before calling any change done.
---

# Verify the SLA Evidence Desk

The rules live on the platform, so a green unit test or a hidden button proves nothing. This drives a
real app as admin, two service owners and a viewer, and compares raw responses with what the server
key can see.

## 1. Static check

```bash
./scripts/check.sh
```

## 2. A running app

Use a preview URL, or run the bundle locally with the values in `.env` (it needs the Supero SDK from
`requirements.txt` in a virtualenv). Work in a copy: the SDK writes its own `CLAUDE.md`, `README.md`
and `.env` entries into the folder it runs in.

```bash
RUN=$(mktemp -d) && cp -R schemas.py config.py setup.py __main__.py requirements.txt ui .env "$RUN" && cd "$RUN"
set -a && . ./.env && set +a
python -m supero.cli --server-only --no-interactive --port 5650
```

After changing `setup.py` or `schemas.py`, apply it from that copy first. Without `--apply-workflows
--live` a changed workflow is reported but not saved.

```bash
python -m supero.cli --setup-only --no-interactive --skip-tests --no-seed --apply-workflows --live
```

## 3. Live probe (about 70 seconds)

In a **second terminal at the repository root** (not inside `$RUN`, which does not hold `scripts/`):

```bash
python3 scripts/verify_live.py --base http://localhost:5650
```

It creates `probe-…` records, deletes them again, and exits 0 only if every check passed. It covers:

- refusals: unconfirmed impact, no contract, closed claim window, second packet
- a forced failure: the saga is `compensated`, no orphan records, investigation unlocked
- a success: packet, credit from the contract terms, approval, publication
- two submits at once: one packet
- isolation, hidden fields, read-only fields and denied entities for each role
- the built-in AI Data Agent: no contract terms, internal notes or other owners' records

`GAP` lines are known limits, not passes. Report them.

The copy holds a `.env`, so stop the app and delete the copy when you are done: `rm -rf "$RUN"`.

## 4. Look at it

Open the app and walk one incident from the board to a published packet as each role. The probe does
not check layout, keyboard use or the vendor feed sync, which runs in the admin's browser.

## Rules

- Never weaken a check to make it pass. A failure is a finding.
- The probe signs in with the passwords in `.env`. Never print or commit them.
- Never leave a test contract behind: a stored contract is what allows a dollar amount to appear.
