#!/usr/bin/env bash
# Append-only TSV decision trail modeled on pstack's show-me-your-work skill.
# Usage: ./scripts/log_decision.sh <phase> <decision> <why> <evidence> <result>
set -euo pipefail

if [[ $# -ne 5 ]]; then
  echo "Usage: $0 <phase> <decision> <why> <evidence> <result>" >&2
  exit 2
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_FILE="${DECISIONS_LOG:-$ROOT_DIR/.audit/decisions.tsv}"
mkdir -p "$(dirname "$LOG_FILE")"

if [[ ! -f "$LOG_FILE" ]]; then
  printf "ts\tphase\tdecision\twhy\tevidence\tresult\n" > "$LOG_FILE"
fi

sanitize() {
  local val="$1"
  val="${val//$'\t'/ }"
  val="${val//$'\r'/ }"
  val="${val//$'\n'/ }"
  case "$val" in
    =*|+*|-*|@*|\"*) val="'$val" ;;
  esac
  printf "%s" "$val"
}

TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
printf "%s\t%s\t%s\t%s\t%s\t%s\n" \
  "$TS" \
  "$(sanitize "$1")" \
  "$(sanitize "$2")" \
  "$(sanitize "$3")" \
  "$(sanitize "$4")" \
  "$(sanitize "$5")" >> "$LOG_FILE"
