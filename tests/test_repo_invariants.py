"""Behavioral tests for structural repo and Supero invariant checks."""

from __future__ import annotations

import importlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

check_invariants = importlib.import_module("check_invariants")


class RepoInvariantsTest(unittest.TestCase):
    def _write_valid_fixture(self, tmp: Path) -> None:
        (tmp / "AGENTS.md").write_text("# Agents\nKeep lean.\n", encoding="utf-8")
        (tmp / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
        (tmp / ".gitignore").write_text(
            "\n".join(check_invariants.REQUIRED_GITIGNORE_ENTRIES) + "\n",
            encoding="utf-8",
        )
        (tmp / ".env.example").write_text("SUPERO_DOMAIN=demo\n", encoding="utf-8")

    def test_current_repo_passes(self) -> None:
        self.assertEqual(check_invariants.check_repo(ROOT), [])

    def test_catches_agents_text_debt(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / "AGENTS.md").write_text("line\n" * 85, encoding="utf-8")
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any("AGENTS.md" in e for e in errors))

    def test_catches_missing_gitignore_entry(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / ".gitignore").write_text(".env\n", encoding="utf-8")
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any(".audit/" in e for e in errors))

    def test_catches_leaked_token_in_env_example(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / ".env.example").write_text(
                "SUPERO_API_KEY=ak_1234567890abcdef\n", encoding="utf-8"
            )
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any("secret pattern" in e for e in errors))

    def test_catches_hyphenated_supero_key(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / ".env.example").write_text(
                "SUPERO_API_KEY=ak_ab-1cd_2ef-3gh_4ij\n", encoding="utf-8"
            )
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any("secret pattern" in e for e in errors))

    def test_catches_too_many_schema_dicts(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            for count, refused in ((20, False), (21, True)):
                (tmp / "schemas.py").write_text(
                    "".join(f'S{i} = {{"schema_type": "object"}}\n' for i in range(count)),
                    encoding="utf-8",
                )
                errors = check_invariants.check_repo(tmp)
                self.assertEqual(any("schema dicts" in e for e in errors), refused)

    def test_catches_modern_api_key_prefixes(self) -> None:
        for sample in (
            "ANTHROPIC_API_KEY=sk-ant-api03-1234567890abcdef\n",
            "OPENAI_API_KEY=sk-proj-1234567890abcdef\n",
            "GH_TOKEN=github_pat_11ABCDEF0123456789\n",
        ):
            with tempfile.TemporaryDirectory() as d:
                tmp = Path(d)
                self._write_valid_fixture(tmp)
                (tmp / ".env.example").write_text(sample, encoding="utf-8")
                errors = check_invariants.check_repo(tmp)
                self.assertTrue(any("secret pattern" in e for e in errors), sample)

    def test_catches_annotated_schema_dicts_over_limit(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / "schemas.py").write_text(
                "".join(f'S{i}: dict = {{"schema_type": "object"}}\n' for i in range(21)),
                encoding="utf-8",
            )
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any("schema dicts" in e for e in errors))

    def test_catches_ui_reads_fetching_denied_entity(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / "setup.py").write_text(
                'POLICIES = [PolicyDef(role="viewer", default_access="none", rules=['
                'PolicyRule(entity="vendor", can_read=True), '
                'PolicyRule(entity="evidence_item", can_read=False)])]\n',
                encoding="utf-8",
            )
            (tmp / "ui").mkdir()
            for decl in ("var", "const"):
                (tmp / "ui" / "app.js").write_text(
                    f"{decl} READS = {{ viewer: ['vendor', 'evidence_item'] }};\n",
                    encoding="utf-8",
                )
                errors = check_invariants.check_repo(tmp)
                self.assertTrue(any("READS.viewer" in e and "evidence_item" in e for e in errors), decl)
            (tmp / "ui" / "app.js").write_text("console.log('no reads map');\n", encoding="utf-8")
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any("missing READS" in e for e in errors))

    def test_catches_custom_non_catalog_supero_role(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write_valid_fixture(tmp)
            (tmp / "setup.py").write_text('PolicyRule(role="CustomApprover")\n', encoding="utf-8")
            errors = check_invariants.check_repo(tmp)
            self.assertTrue(any("CustomApprover" in e for e in errors))

    def test_decision_logger_sanitizes_and_appends(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            log_path = Path(d) / "decisions.tsv"
            env = {"DECISIONS_LOG": str(log_path), "PATH": "/usr/bin:/bin"}
            result = subprocess.run(
                [
                    "bash",
                    str(ROOT / "scripts/log_decision.sh"),
                    "init",
                    "Bootstrap repo",
                    "Check formula\tneutralization",
                    "=SUM(A1:A2)",
                    "pass",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), 2)
            self.assertIn("'=SUM(A1:A2)", rows[1])
            self.assertNotIn("\tneutralization", rows[1])

    def test_clear_ai_chat_storage_wipes_supero_chat_keys(self) -> None:
        src = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        start = src.index("function clearAiChatStorage()")
        end = src.index("  // By capability:", start)
        snippet = src[start:end]
        node_script = (
            "const store = {"
            "  'supero_chat_d_t_p': '{\"messages\":[{\"role\":\"assistant\",\"content\":\"secret\"}]}',"
            "  'supero_chat_other': '1',"
            "  'keep_me': 'ok'"
            "};"
            "let clearedClient = false;"
            "global.client = { domain: 'd' };"
            "global._aiChatClearHistory = () => { clearedClient = true; };"
            "global.localStorage = {"
            "  get length() { return Object.keys(store).length; },"
            "  key(i) { return Object.keys(store)[i] || null; },"
            "  removeItem(k) { delete store[k]; }"
            "};"
            + snippet
            + "clearAiChatStorage();"
            + "console.log(JSON.stringify({ clearedClient, keys: Object.keys(store) }));"
        )
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        import json

        out = json.loads(proc.stdout)
        self.assertTrue(out["clearedClient"])
        self.assertEqual(out["keys"], ["keep_me"])
        self.assertIn("clearAiChatStorage(); client.logout();", src)


if __name__ == "__main__":
    unittest.main()
