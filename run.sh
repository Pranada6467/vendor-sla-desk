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
  set -a
  # shellcheck disable=SC1091
  . "$RUN_DIR/.env"
  set +a
fi

cd "$RUN_DIR"
python3 -m supero.cli "$@"
