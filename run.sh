#!/usr/bin/env bash
# Runs the Supero app from an isolated copy so supero.cli cannot overwrite repo README.md/CLAUDE.md/.env.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
[ -d "$ROOT_DIR/.venv" ] || python3 -m venv "$ROOT_DIR/.venv"
# shellcheck disable=SC1091
source "$ROOT_DIR/.venv/bin/activate"
pip install -q -r "$ROOT_DIR/requirements.txt"

RUN_DIR="$(mktemp -d)"
trap 'rm -rf "$RUN_DIR"' EXIT
cp -R "$ROOT_DIR/schemas.py" "$ROOT_DIR/config.py" "$ROOT_DIR/setup.py" \
  "$ROOT_DIR/__main__.py" "$ROOT_DIR/requirements.txt" "$ROOT_DIR/ui" "$RUN_DIR/"
if [ -f "$ROOT_DIR/.env" ]; then
  cp "$ROOT_DIR/.env" "$RUN_DIR/.env"
fi

# Load .env literally (no shell expansion on $, spaces, or quotes) before launching supero.cli.
cd "$RUN_DIR"
python3 - "$@" <<'PY'
import os, pathlib, sys
env_path = pathlib.Path(".env")
if env_path.is_file():
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip("'\""))
os.execv(sys.executable, [sys.executable, "-m", "supero.cli", *sys.argv[1:]])
PY
