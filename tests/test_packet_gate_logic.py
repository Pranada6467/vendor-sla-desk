"""Unit tests for PACKET_GATE JsonLogic contract-tier and ownership validation."""

from __future__ import annotations

import importlib
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


# supero 3.7.82 rule_eval.SUPPORTED_OPERATORS, plus three the live workflow engine also runs.
# `all`, `reduce`, `map` and `some` are not there, and saving a workflow does not check this.
ENGINE_OPERATORS = {
    "if", "?:", "and", "or", "var", "==", "===", "!=", "!==", "<", "<=", ">", ">=", "!", "!!",
    "+", "-", "*", "/", "%", "min", "max", "in", "cat",
    "now", "date_diff_days", "round",
}


def load_setup_module() -> Any:
    saved = {k: sys.modules.get(k) for k in ("supero", "supero.app_setup", "setup")}
    mod = types.ModuleType("supero.app_setup")
    mod.AppSetup = lambda *a, **kw: None
    mod.PolicyDef = lambda **kw: kw
    mod.PolicyRule = lambda **kw: kw
    mod.make_seed_record = lambda *a, **kw: (lambda *x, **y: False)
    pkg = types.ModuleType("supero")
    pkg.app_setup = mod
    sys.modules["supero"] = pkg
    sys.modules["supero.app_setup"] = mod
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    sys.modules.pop("setup", None)
    try:
        return importlib.import_module("setup")
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


def get_var(data: Any, path: str) -> Any:
    cur = data
    for part in str(path).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def eval_jl(expr: Any, data: dict[str, Any]) -> Any:
    if not isinstance(expr, dict) or len(expr) != 1:
        return expr
    op, args = next(iter(expr.items()))
    args = args if isinstance(args, list) else [args]
    if op == "var":
        return get_var(data, args[0])
    if op == "if":
        for i in range(0, len(args) - 1, 2):
            if eval_jl(args[i], data):
                return eval_jl(args[i + 1], data)
        return eval_jl(args[-1], data) if len(args) % 2 == 1 else None
    if op == "and":
        res = True
        for a in args:
            res = eval_jl(a, data)
            if not res:
                return res
        return res
    if op == "or":
        res = False
        for a in args:
            res = eval_jl(a, data)
            if res:
                return res
        return res
    if op == "!":
        return not bool(eval_jl(args[0], data))
    if op == "!!":
        return bool(eval_jl(args[0], data))
    if op == "==":
        return eval_jl(args[0], data) == eval_jl(args[1], data)
    if op == "!=":
        return eval_jl(args[0], data) != eval_jl(args[1], data)
    if op in ("<", "<=", ">", ">="):
        # Like the engine: an ordering with a missing or differently typed operand is False.
        left, right = eval_jl(args[0], data), eval_jl(args[1], data)
        numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (left, right))
        if not numbers:
            return False
        return {"<": left < right, "<=": left <= right,
                ">": left > right, ">=": left >= right}[op]
    if op == "+":
        return sum(eval_jl(a, data) for a in args)
    if op == "-":
        return eval_jl(args[0], data) - eval_jl(args[1], data)
    if op == "in":
        needle, haystack = eval_jl(args[0], data), eval_jl(args[1], data)
        return haystack is not None and needle in haystack
    if op == "*":
        val = 1
        for a in args:
            val *= eval_jl(a, data)
        return val
    if op == "/":
        return eval_jl(args[0], data) / eval_jl(args[1], data)
    if op == "min":
        return min(eval_jl(a, data) for a in args)
    if op == "max":
        return max(eval_jl(a, data) for a in args)
    if op == "round":
        return round(eval_jl(args[0], data), eval_jl(args[1], data))
    if op == "cat":
        return "".join("" if eval_jl(a, data) is None else str(eval_jl(a, data)) for a in args)
    if op == "now":
        return "2026-12-28T00:00:00Z"
    if op == "date_diff_days":
        a = datetime.fromisoformat(eval_jl(args[0], data))
        b = datetime.fromisoformat(eval_jl(args[1], data))
        return (b - a).days
    raise ValueError(f"Unsupported JsonLogic op: {op}")


class PacketGateLogicTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.setup_mod = load_setup_module()
        cls.steps = {s["id"]: s for s in cls.setup_mod.PACKET_GATE["steps"]}

    def run_gate(
        self,
        *,
        duration_minutes: int | None = 600,
        tiers: Any = None,
        service_owner: str = "alice@vsla.demo",
        request_sla_credit: bool = True,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        if tiers is None:
            tiers = [{"below_uptime_pct": 99.0, "credit_pct": 25}, {"below_uptime_pct": 99.9, "credit_pct": 10}]
        ctx: dict[str, Any] = {
            "input": {
                "investigation_uuid": "inv-1",
                "owner_username": "alice@vsla.demo",
                "request_sla_credit": request_sla_credit,
            },
            "steps": {
                "read_investigation": {"output": {"data": {"investigation": {
                    "uuid": "inv-1", "owner_username": "alice@vsla.demo",
                    "investigation_state": "confirmed", "packet_round": 1,
                }}}},
                "read_incident": {"output": {"data": {"vendor_incident": {
                    "uuid": "inc-1", "vendor_uuid": "v-1",
                    "resolved_at": "2026-12-27T00:00:00Z", "duration_minutes": duration_minutes,
                }}}},
                "read_service": {"output": {"data": {"internal_service": {
                    "uuid": "svc-1", "owner_username": service_owner, "display_name": "Checkout",
                }}}},
                "read_vendor": {"output": {"data": {"vendor": {"uuid": "v-1", "display_name": "GitHub"}}}},
                "read_contract": {"output": {"data": {"vendor_contract": {
                    "uuid": "c-1", "vendor_uuid": "v-1", "annual_contract_value_usd": 120000,
                    "claim_window_days": 30, "sla_credit_tiers_json": tiers,
                }}}},
            },
        }
        for sid in ("facts", "tier_eval", "decision", "credit"):
            ctx["steps"][sid] = {
                "output": {k: eval_jl(v["$expr"], ctx) for k, v in self.steps[sid]["output_map"].items()}
            }
        return ctx["steps"]["facts"]["output"], ctx["steps"]["decision"]["output"], ctx["steps"]["credit"]["output"]

    def test_descending_and_ascending_tiers_produce_same_max_credit(self) -> None:
        _, dec_asc, cred_asc = self.run_gate(
            duration_minutes=600,
            tiers=[{"below_uptime_pct": 99.0, "credit_pct": 25}, {"below_uptime_pct": 99.9, "credit_pct": 10}],
        )
        _, dec_desc, cred_desc = self.run_gate(
            duration_minutes=600,
            tiers=[{"below_uptime_pct": 99.9, "credit_pct": 10}, {"below_uptime_pct": 99.0, "credit_pct": 25}],
        )
        self.assertEqual(dec_asc["reason"], "")
        self.assertEqual(dec_desc["reason"], "")
        self.assertEqual(cred_asc["usd"], 2500.0)
        self.assertEqual(cred_desc["usd"], 2500.0)

    def test_refuses_malformed_empty_overbounded_or_five_tier_schedules(self) -> None:
        good = {"below_uptime_pct": 99.0, "credit_pct": 25}
        for bad in (
            [],
            {"below_uptime_pct": 99.9, "credit_pct": 10},
            {"0": good},
            [good, {}],
            [good, {"below_uptime": 99.9, "credit_pct": 10}],
            [good] * 4 + [{}, good],
            [{"below_uptime_pct": 99.9, "credit_pct": 2500}],
            [{"below_uptime_pct": 99.9}],
            [{"below_uptime_pct": "99.9", "credit_pct": 10}],
            [{"below_uptime_pct": 95 + i, "credit_pct": 10} for i in range(5)],
        ):
            facts, dec, cred = self.run_gate(tiers=bad)
            self.assertFalse(facts["tiers_valid"], bad)
            self.assertIn("invalid", dec["reason"].lower(), bad)
            self.assertIsNone(cred["usd"], bad)

    def test_null_entry_is_ignored_and_cannot_raise_the_credit(self) -> None:
        # Known limit: the engine cannot tell a null slot from a missing one.
        good = {"below_uptime_pct": 99.0, "credit_pct": 25}
        facts, dec, cred = self.run_gate(tiers=[good, None])
        self.assertTrue(facts["tiers_valid"])
        self.assertEqual(dec["reason"], "")
        self.assertEqual(cred["usd"], 2500.0)

    def test_workflows_use_only_operators_the_engine_runs(self) -> None:
        def walk(node: Any) -> set[str]:
            if isinstance(node, list):
                return set().union(*map(walk, node))
            if not isinstance(node, dict):
                return set()
            found = set()
            for key, value in node.items():
                if key == "$expr" or key == "rule":
                    found |= operators(value)
                else:
                    found |= walk(value)
            return found

        def operators(expr: Any) -> set[str]:
            if isinstance(expr, list):
                return set().union(*map(operators, expr))
            if not isinstance(expr, dict):
                return set()
            (op, args), = expr.items()
            return {op} | operators(args)

        used = walk([self.setup_mod.PACKET_GATE, self.setup_mod.PACKET_SAGA])
        self.assertIn("var", used)
        self.assertEqual(used - ENGINE_OPERATORS, set())

    def test_refuses_missing_duration_and_zero_breach_and_other_owners_service(self) -> None:
        _, dec_dur, _ = self.run_gate(duration_minutes=None)
        self.assertIn("no recorded duration", dec_dur["reason"].lower())

        _, dec_met, _ = self.run_gate(duration_minutes=10)
        self.assertIn("did not breach", dec_met["reason"].lower())

        _, dec_owner, _ = self.run_gate(service_owner="bob@vsla.demo")
        self.assertIn("another service owner", dec_owner["reason"].lower())


if __name__ == "__main__":
    unittest.main()
