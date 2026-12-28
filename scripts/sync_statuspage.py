#!/usr/bin/env python3
"""Sync and parity-check live Statuspage v2 incident feeds into Supero.

Usage:
    python3 scripts/sync_statuspage.py --dry-run
    python3 scripts/sync_statuspage.py --sync
    python3 scripts/sync_statuspage.py --check-parity

Uses only the Python standard library so cold clones work without extra installs.
Never prints credentials or API keys.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import ssl
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESOLVED_STATUSES = {"resolved", "postmortem", "completed"}
DEFAULT_VENDORS = (
    ("github", "GitHub", "https://www.githubstatus.com"),
    ("cloudflare", "Cloudflare", "https://www.cloudflarestatus.com"),
    ("openai", "OpenAI", "https://status.openai.com"),
    ("claude", "Claude", "https://status.claude.com"),
    ("vercel", "Vercel", "https://www.vercel-status.com"),
    ("snowflake", "Snowflake", "https://status.snowflake.com"),
)


def ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def parse_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def normalize_incident(
    vendor_slug: str,
    vendor_uuid: str,
    base_url: str,
    raw: dict[str, Any],
) -> dict[str, Any]:
    """Normalize a Statuspage v2 incident dict, handling OpenAI/Snowflake/Vercel quirks."""
    external_id = str(raw.get("id") or "").strip()
    if not external_id:
        raise ValueError("Statuspage incident is missing required 'id'")

    status = str(raw.get("status") or "investigating").strip().lower()
    impact = str(raw.get("impact") or "none").strip().lower()
    updates = raw.get("incident_updates")
    first_update_ts = None
    if isinstance(updates, list) and updates:
        oldest = updates[-1]
        if isinstance(oldest, dict):
            first_update_ts = oldest.get("created_at")

    started_at = raw.get("started_at") or raw.get("created_at") or first_update_ts
    resolved_at = raw.get("resolved_at")
    if not resolved_at and status in RESOLVED_STATUSES:
        resolved_at = raw.get("updated_at")

    start_dt = parse_iso(started_at)
    end_dt = parse_iso(resolved_at)
    duration_minutes: int | None = None
    if start_dt and end_dt:
        duration_minutes = max(0, round((end_dt - start_dt).total_seconds() / 60))

    raw_components = raw.get("components")
    components: list[str] = []
    if isinstance(raw_components, list):
        for comp in raw_components:
            if isinstance(comp, dict) and comp.get("name"):
                components.append(str(comp["name"]).strip())
            elif isinstance(comp, str) and comp.strip():
                components.append(comp.strip())

    clean_base = base_url.rstrip("/")
    source_url = str(raw.get("shortlink") or f"{clean_base}/incidents/{external_id}").strip()
    record_name = f"{vendor_slug}-{external_id}"
    title = str(raw.get("name") or f"Incident {external_id}").strip()

    return {
        "name": record_name,
        "display_name": title[:120],
        "parent_type": "tenant",
        "vendor_uuid": vendor_uuid,
        "external_id": external_id,
        "title": title,
        "impact": impact,
        "status": status,
        "started_at": started_at,
        "resolved_at": resolved_at,
        "duration_minutes": duration_minutes,
        "affected_components_json": components,
        "source_url": source_url,
    }


def fetch_json(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
) -> tuple[int, Any]:
    req = urllib.request.Request(
        url,
        method=method,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 vendor-sla-desk-sync",
            **(headers or {}),
        },
    )
    ctx = ssl_context() if url.startswith("https") else None
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "replace")
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, raw[:300]
    except (TimeoutError, ConnectionError, urllib.error.URLError) as err:
        return 0, {"error": str(err)}


def load_env(path: pathlib.Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    return env


def fetch_vendor_incidents(base_url: str) -> list[dict[str, Any]]:
    url = f"{base_url.rstrip('/')}/api/v2/incidents.json"
    status, payload = fetch_json(url)
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"Statuspage fetch failed for {url}: HTTP {status}")
    incidents = payload.get("incidents")
    if not isinstance(incidents, list):
        raise RuntimeError(f"Unexpected payload from {url}: missing 'incidents' list")
    return incidents


MUTABLE_FIELDS = (
    "title",
    "status",
    "impact",
    "started_at",
    "resolved_at",
    "duration_minutes",
    "affected_components_json",
    "source_url",
)


def incident_changed(existing: dict[str, Any], item: dict[str, Any]) -> bool:
    for field in MUTABLE_FIELDS:
        old_val = existing.get(field)
        new_val = item.get(field)
        if field == "affected_components_json":
            if (old_val or []) != (new_val or []):
                return True
        elif field in ("started_at", "resolved_at"):
            # Supero returns "...56.515000" for an upstream "...56.515Z": compare instants.
            if parse_iso(old_val) != parse_iso(new_val):
                return True
        elif old_val != new_val:
            return True
    return False


def query_supero(api: str, domain: str, headers: dict[str, str], entity: str) -> list[dict[str, Any]]:
    page_size = 200
    offset = 0
    rows: list[dict[str, Any]] = []
    while True:
        status, payload = fetch_json(
            f"{api}/api/v1/crud/{domain}/query",
            method="POST",
            body={"type": f"vsla:{entity}", "limit": page_size, "offset": offset},
            headers=headers,
        )
        if status != 200 or not isinstance(payload, dict):
            raise RuntimeError(f"Supero query failed for {entity}: HTTP {status}")
        batch = payload.get("results")
        if not isinstance(batch, list):
            raise RuntimeError(f"Malformed Supero query payload for {entity}: missing results list")
        rows.extend(batch)
        if len(batch) < page_size:
            return rows
        offset += len(batch)


def run_dry(limit_per_vendor: int) -> int:
    total = 0
    for slug, label, base_url in DEFAULT_VENDORS:
        raw_incidents = fetch_vendor_incidents(base_url)[:limit_per_vendor]
        normalized = [normalize_incident(slug, "dry-run", base_url, item) for item in raw_incidents]
        active = sum(1 for item in normalized if item["status"] not in RESOLVED_STATUSES)
        missing_components = sum(1 for item in normalized if not item["affected_components_json"])
        total += len(normalized)
        print(
            f"{label:10s}  fetched={len(normalized):2d}  active={active}  "
            f"empty_components={missing_components}"
        )
    print(f"DRY RUN OK: normalized {total} live incidents across {len(DEFAULT_VENDORS)} vendors.")
    return 0


def run_against_supero(mode: str, limit_per_vendor: int) -> int:
    env = load_env(ROOT / ".env")
    for req_key in ("SUPERO_API_BASE", "SUPERO_DOMAIN", "SUPERO_API_KEY"):
        if not env.get(req_key):
            print(f"Missing {req_key} in .env", file=sys.stderr)
            return 2

    api = env["SUPERO_API_BASE"].rstrip("/")
    domain = env["SUPERO_DOMAIN"]
    headers = {"X-API-Key": env["SUPERO_API_KEY"], "X-Domain": domain}

    vendors = query_supero(api, domain, headers, "vendor")
    stored = query_supero(api, domain, headers, "vendor_incident")
    by_name = {row.get("name"): row for row in stored if isinstance(row, dict) and row.get("name")}

    active_vendors = [v for v in vendors if v.get("active", True)]
    if not active_vendors:
        raise RuntimeError("No active vendors found in Supero; seed vendors before syncing or checking parity.")

    created = updated = skipped = missing_in_supero = field_mismatches = 0
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    for vendor in active_vendors:
        slug = vendor.get("slug") or vendor.get("name")
        base_url = vendor.get("statuspage_base_url")
        vendor_uuid = vendor.get("uuid")
        if not slug or not base_url or not vendor_uuid:
            raise RuntimeError(f"Active vendor record is missing required sync fields: {vendor.get('uuid')}")

        raw_incidents = fetch_vendor_incidents(base_url)[:limit_per_vendor]
        normalized = [normalize_incident(slug, vendor_uuid, base_url, item) for item in raw_incidents]

        if mode == "parity":
            vendor_missing = 0
            vendor_drift = 0
            for item in normalized:
                existing = by_name.get(item["name"])
                if not existing:
                    vendor_missing += 1
                    missing_in_supero += 1
                elif incident_changed(existing, item):
                    vendor_drift += 1
                    field_mismatches += 1
            print(
                f"PARITY {slug:10s}  upstream={len(normalized):2d}  "
                f"missing={vendor_missing}  field_drift={vendor_drift}"
            )
            continue

        for item in normalized:
            existing = by_name.get(item["name"])
            if not existing:
                st, _ = fetch_json(
                    f"{api}/api/v1/crud/{domain}/vsla:vendor_incident",
                    method="POST",
                    body=item,
                    headers=headers,
                )
                if st in (200, 201):
                    created += 1
                elif st == 409:
                    skipped += 1
                else:
                    raise RuntimeError(f"Create {item['name']} failed: HTTP {st}")
            else:
                if incident_changed(existing, item):
                    st, _ = fetch_json(
                        f"{api}/api/v1/crud/{domain}/vsla:vendor_incident/{existing['uuid']}",
                        method="PUT",
                        body={field: item[field] for field in MUTABLE_FIELDS},
                        headers=headers,
                    )
                    if st != 200:
                        raise RuntimeError(f"Update {item['name']} failed: HTTP {st}")
                    updated += 1
                else:
                    skipped += 1

        sync_st, _ = fetch_json(
            f"{api}/api/v1/crud/{domain}/vsla:vendor/{vendor_uuid}",
            method="PUT",
            body={"last_synced_at": now_iso},
            headers=headers,
        )
        if sync_st != 200:
            raise RuntimeError(f"Updating last_synced_at for {slug} failed: HTTP {sync_st}")

    if mode == "parity":
        if missing_in_supero or field_mismatches:
            print(
                f"PARITY DRIFT: missing={missing_in_supero}, field_mismatches={field_mismatches}. "
                "Run `python3 scripts/sync_statuspage.py --sync` to refresh."
            )
            return 1
        print("PARITY OK: Supero matches live upstream Statuspage v2 feeds.")
        return 0

    print(f"SYNC OK: created={created}, updated={updated}, unchanged={skipped}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync or parity-check live Statuspage v2 feeds.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="Fetch and normalize live feeds only.")
    group.add_argument("--sync", action="store_true", help="Upsert live incidents into Supero.")
    group.add_argument(
        "--check-parity", action="store_true", help="Verify Supero matches live upstream feeds."
    )
    parser.add_argument("--limit", type=int, default=25, help="Max incidents per vendor (default 25).")
    args = parser.parse_args()

    if args.dry_run:
        return run_dry(args.limit)
    return run_against_supero("parity" if args.check_parity else "sync", args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
