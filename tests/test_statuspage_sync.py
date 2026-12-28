"""Unit tests for Statuspage v2 normalization and live feed quirk handling."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

sync_statuspage = importlib.import_module("sync_statuspage")


class StatuspageNormalizationTest(unittest.TestCase):
    def test_openai_quirk_missing_components_started_at_and_shortlink(self) -> None:
        raw = {
            "id": "oa-001",
            "name": "Elevated API error rates",
            "status": "resolved",
            "impact": "major",
            "created_at": "2026-12-20T10:00:00Z",
            "resolved_at": "2026-12-20T11:30:00Z",
        }
        out = sync_statuspage.normalize_incident("openai", "v-1", "https://status.openai.com/", raw)
        self.assertEqual(out["name"], "openai-oa-001")
        self.assertEqual(out["started_at"], "2026-12-20T10:00:00Z")
        self.assertEqual(out["duration_minutes"], 90)
        self.assertEqual(out["affected_components_json"], [])
        self.assertEqual(out["source_url"], "https://status.openai.com/incidents/oa-001")

    def test_snowflake_postmortem_falls_back_to_updated_at_when_resolved_at_missing(self) -> None:
        raw = {
            "id": "sf-99",
            "name": "Warehouse latency in us-west-2",
            "status": "POSTMORTEM",
            "impact": "minor",
            "started_at": "2026-12-18T08:00:00Z",
            "updated_at": "2026-12-18T08:45:00Z",
            "components": [{"name": "AWS US West"}],
        }
        out = sync_statuspage.normalize_incident(
            "snowflake", "v-2", "https://status.snowflake.com", raw
        )
        self.assertEqual(out["status"], "postmortem")
        self.assertEqual(out["resolved_at"], "2026-12-18T08:45:00Z")
        self.assertEqual(out["duration_minutes"], 45)
        self.assertEqual(out["affected_components_json"], ["AWS US West"])

    def test_vercel_maintenance_and_ongoing_incident(self) -> None:
        raw = {
            "id": "vc-42",
            "name": "Scheduled edge upgrade",
            "status": "in_progress",
            "impact": "maintenance",
            "started_at": "2026-12-28T05:00:00Z",
            "resolved_at": None,
            "shortlink": "https://stspg.io/vc-42",
        }
        out = sync_statuspage.normalize_incident(
            "vercel", "v-3", "https://www.vercel-status.com", raw
        )
        self.assertEqual(out["impact"], "maintenance")
        self.assertIsNone(out["duration_minutes"])
        self.assertEqual(out["source_url"], "https://stspg.io/vc-42")

    def test_clamps_negative_clock_skew_duration_to_zero(self) -> None:
        raw = {
            "id": "gh-7",
            "name": "Brief Actions delay",
            "status": "resolved",
            "impact": "minor",
            "started_at": "2026-12-28T10:05:00Z",
            "resolved_at": "2026-12-28T10:00:00Z",
        }
        out = sync_statuspage.normalize_incident(
            "github", "v-4", "https://www.githubstatus.com", raw
        )
        self.assertEqual(out["duration_minutes"], 0)

    def test_rejects_incident_without_id(self) -> None:
        with self.assertRaises(ValueError):
            sync_statuspage.normalize_incident("github", "v-4", "https://www.githubstatus.com", {})

    def test_detects_reopen_and_component_changes(self) -> None:
        existing = {
            "title": "API outage",
            "status": "resolved",
            "impact": "major",
            "started_at": "2026-12-28T05:00:00Z",
            "resolved_at": "2026-12-28T06:00:00Z",
            "duration_minutes": 60,
            "affected_components_json": ["API"],
            "source_url": "https://status.example.com/incidents/1",
        }
        reopened = dict(existing, status="investigating", resolved_at=None, duration_minutes=None)
        self.assertTrue(sync_statuspage.incident_changed(existing, reopened))
        renamed_comp = dict(existing, affected_components_json=["Webhooks"])
        self.assertTrue(sync_statuspage.incident_changed(existing, renamed_comp))
        self.assertFalse(sync_statuspage.incident_changed(existing, dict(existing)))

    def test_timestamps_compare_as_instants_not_strings(self) -> None:
        stored = {"started_at": "2026-12-28T05:00:00.515000"}
        same = {"started_at": "2026-12-28T05:00:00.515Z"}
        later = {"started_at": "2026-12-28T05:00:01.515Z"}
        self.assertFalse(sync_statuspage.incident_changed(stored, same))
        self.assertTrue(sync_statuspage.incident_changed(stored, later))


if __name__ == "__main__":
    unittest.main()
