#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Checking repo and Supero structural invariants"
python3 scripts/check_invariants.py

echo "==> Compiling Python files"
PY_FILES="$(find . -maxdepth 3 -name '*.py' -not -path './.venv/*' -not -path './node_modules/*')"
if [[ -n "$PY_FILES" ]]; then
  # shellcheck disable=SC2086
  python3 -m py_compile $PY_FILES
fi

if [[ -f "ui/app.js" ]]; then
  echo "==> Checking ui/app.js syntax"
  node --check ui/app.js
fi

echo "==> Running test suite"
if [[ -x ".venv/bin/pytest" ]]; then
  .venv/bin/pytest -q
elif command -v pytest >/dev/null 2>&1; then
  pytest -q
else
  python3 -m unittest discover -s tests -v
fi

if [[ -x ".venv/bin/ruff" ]]; then
  echo "==> Running ruff"
  .venv/bin/ruff check .
elif command -v ruff >/dev/null 2>&1; then
  echo "==> Running ruff"
  ruff check .
fi

echo "PASS: all local/CI verification checks succeeded."
