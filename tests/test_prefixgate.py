"""Zero-dependency tests (stdlib unittest). Run: python -m unittest discover -s tests"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from prefixgate import (CostModel, PrefixPacker, StateStore, TelemetryLedger,
                        VerificationGate)


class TestPrefixPacker(unittest.TestCase):
    def test_prefix_immutable_tail_appended(self):
        p = PrefixPacker("RULES", "SCHEMA")
        a = p.pack("order-1")
        b = p.pack("order-2")
        self.assertTrue(a.startswith(p.prefix))
        self.assertTrue(b.startswith(p.prefix))
        self.assertEqual(p.digest, p.digest)          # the key never moves
        self.assertNotEqual(a, b)                     # the tail varies

    def test_empty_prefix_refused(self):
        with self.assertRaises(ValueError):
            PrefixPacker()

    def test_stability_history(self):
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "hist.jsonl"
            p1 = PrefixPacker("rules v1")
            self.assertEqual(p1.stability(h), "FIRST-RECORD")
            self.assertEqual(p1.stability(h), "STABLE")
            p2 = PrefixPacker("rules v2")
            self.assertEqual(p2.stability(h), "AMENDED")

    def test_volatile_byte_in_prefix_changes_digest(self):
        p1 = PrefixPacker("rules for ORD-1")
        p2 = PrefixPacker("rules for ORD-2")
        self.assertNotEqual(p1.digest, p2.digest)     # the naive mistake


class TestCostModel(unittest.TestCase):
    def test_cached_discount(self):
        m = CostModel(1.0, 3.0, 0.1)
        fresh = m.cost(1000, 100, 0)
        cached = m.cost(1000, 100, 900)
        self.assertLess(cached, fresh)
        self.assertAlmostEqual(fresh, (1000 * 1.0 + 100 * 3.0) / 1e6)


class TestVerificationGate(unittest.TestCase):
    def _gate(self, td, responses, verify):
        calls = {"n": 0}

        def call_fn(prompt):
            r = responses[min(calls["n"], len(responses) - 1)]
            calls["n"] += 1
            return r, {"prompt_tokens": 100, "completion_tokens": 10,
                       "cached_tokens": 90}

        return VerificationGate(call_fn, verify, packer=PrefixPacker("rules"),
                                ledger=TelemetryLedger(Path(td) / "l.jsonl"),
                                max_retries=2)

    def test_pass_first_attempt(self):
        with tempfile.TemporaryDirectory() as td:
            g = self._gate(td, ['{"ok": true}'], lambda r: json.loads(r)["ok"])
            res = g.run("payload", task_id="t1")
            self.assertTrue(res.passed)
            self.assertEqual(res.attempts, 1)

    def test_retry_then_pass(self):
        with tempfile.TemporaryDirectory() as td:
            g = self._gate(td, ['{"ok": false}', '{"ok": true}'],
                           lambda r: json.loads(r)["ok"])
            res = g.run("payload")
            self.assertTrue(res.passed)
            self.assertEqual(res.attempts, 2)

    def test_unverified_never_passes(self):
        with tempfile.TemporaryDirectory() as td:
            g = self._gate(td, ['{"ok": false}'], lambda r: json.loads(r)["ok"])
            res = g.run("payload")
            self.assertFalse(res.passed)
            self.assertEqual(res.attempts, 3)         # bounded: 1 + 2 retries

    def test_ledger_summary_math(self):
        with tempfile.TemporaryDirectory() as td:
            led = TelemetryLedger(Path(td) / "l.jsonl")
            led.record(task_id="a", passed=True, attempts=1, cached_tokens=90,
                       cost_usd=0.001)
            led.record(task_id="b", passed=False, attempts=3, cached_tokens=0,
                       cost_usd=0.003)
            s = led.summary()
            self.assertEqual(s["tasks"], 2)
            self.assertEqual(s["verified"], 1)
            self.assertEqual(s["cache_hit_rate"], 0.5)
            self.assertEqual(s["retry_waste_attempts"], 3)   # 0 + 3
            self.assertEqual(s["cost_per_verified_task_usd"], 0.004)


class TestStateStore(unittest.TestCase):
    def test_persistence_across_instances(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            s1 = StateStore(p)
            s1.set("cursor", 42)
            s2 = StateStore(p)
            self.assertEqual(s2.get("cursor"), 42)
            self.assertEqual(s2.get("missing", "d"), "d")


if __name__ == "__main__":
    unittest.main()