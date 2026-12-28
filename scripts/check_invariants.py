#!/usr/bin/env python3
"""Structural repo and Supero invariant checks (Poteto Pyramid Layer 2)."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

MAX_AGENTS_LINES = 80
REQUIRED_GITIGNORE_ENTRIES = (
    ".env",
    "decisions.tsv",
    ".audit/",
    "todo.md",
    ".verify-artifacts/",
)
SECRET_PATTERNS = (
    re.compile(r"\bak_[A-Za-z0-9]{12,}\b"),
    # Supero project keys carry hyphens and underscores, so the plain pattern misses them.
    re.compile(r"\bak_(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[opsu]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
)
ALLOWED_TENANT_ROLES = {"tenant_admin", "tenant_user", "viewer"}
MAX_SUPERO_SCHEMAS = 20


def count_schema_dicts(source: str) -> int:
    """Count module-level Supero schema dicts (`Name = {"schema_type": ...}`)."""
    return sum(
        isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Dict)
        and any(isinstance(k, ast.Constant) and k.value == "schema_type" for k in node.value.keys)
        for node in ast.parse(source).body
    )


def check_repo(root: Path) -> list[str]:
    errors: list[str] = []

    agents_path = root / "AGENTS.md"
    if not agents_path.is_file():
        errors.append("Missing AGENTS.md. Create a lean AGENTS.md (<= 80 lines).")
    else:
        lines = agents_path.read_text(encoding="utf-8").splitlines()
        if len(lines) > MAX_AGENTS_LINES:
            errors.append(
                f"AGENTS.md has {len(lines)} lines (limit {MAX_AGENTS_LINES}). "
                "Move enforceable rules into scripts/check_invariants.py or on-demand skills."
            )

    claude_path = root / "CLAUDE.md"
    if not claude_path.is_file():
        errors.append("Missing CLAUDE.md. Add CLAUDE.md containing '@AGENTS.md'.")
    else:
        claude_text = claude_path.read_text(encoding="utf-8").strip()
        if "@AGENTS.md" not in claude_text:
            errors.append(
                "CLAUDE.md must reference '@AGENTS.md' instead of duplicating instructions."
            )

    gitignore_path = root / ".gitignore"
    if not gitignore_path.is_file():
        errors.append("Missing .gitignore. Add required pstack and secret ignore entries.")
    else:
        entries = {
            line.strip()
            for line in gitignore_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        for required in REQUIRED_GITIGNORE_ENTRIES:
            if required not in entries:
                errors.append(
                    f".gitignore is missing '{required}'. Add it to protect secrets and scratch trails."
                )

    env_example = root / ".env.example"
    if not env_example.is_file():
        errors.append("Missing .env.example. Add template Supero env variables without real secrets.")
    else:
        env_text = env_example.read_text(encoding="utf-8")
        for pattern in SECRET_PATTERNS:
            if pattern.search(env_text):
                errors.append(
                    f".env.example matches secret pattern '{pattern.pattern}'. Replace with a placeholder."
                )

    schemas_path = root / "schemas.py"
    if schemas_path.is_file():
        schema_text = schemas_path.read_text(encoding="utf-8")
        schema_defs = re.findall(r"^\s*class\s+\w+\s*\(", schema_text, flags=re.MULTILINE)
        if len(schema_defs) > MAX_SUPERO_SCHEMAS:
            errors.append(
                f"schemas.py defines {len(schema_defs)} classes (Supero free-tier limit is {MAX_SUPERO_SCHEMAS})."
            )
        schema_dicts = count_schema_dicts(schema_text)
        if schema_dicts > MAX_SUPERO_SCHEMAS:
            errors.append(
                f"schemas.py defines {schema_dicts} schema dicts "
                f"(Supero free-tier limit is {MAX_SUPERO_SCHEMAS})."
            )

    setup_path = root / "setup.py"
    if setup_path.is_file():
        setup_text = setup_path.read_text(encoding="utf-8")
        for role in re.findall(r'role\s*=\s*["\']([^"\']+)["\']', setup_text):
            if role not in ALLOWED_TENANT_ROLES and not role.startswith(("domain_", "project_", "platform_")):
                errors.append(
                    f"setup.py uses non-catalog role '{role}'. Use Supero fixed roles: {sorted(ALLOWED_TENANT_ROLES)}."
                )

    return errors


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    errors = check_repo(root)
    if errors:
        for err in errors:
            print(f"INVARIANT FAIL: {err}", file=sys.stderr)
        return 1
    print("OK: all repo and Supero structural invariants passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
