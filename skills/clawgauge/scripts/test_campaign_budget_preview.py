"""Synthetic-only frozen budget preview tests; no provider authorization."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import unittest

from scripts import estimate_campaign as e
from scripts import generalized_campaign as g


class CampaignBudgetPreviewTests(unittest.TestCase):
    def test_missing_assumptions_are_nq_with_exact_507_cells(self):
        plan = g.build_plan(g.load_protocol())
        result = e.preview(plan, None, None, "sealed_pricing_token_time_assumptions_missing")
        self.assertEqual(result["cells_planned"], 507)
        self.assertEqual(set(result["route_cell_counts"].values()), {39})
        self.assertEqual((result["status"], result["authorized_candidate_calls"],
                          result["cost_cap_usd"]), ("not_qualified", 0, None))

    def test_host_sealed_synthetic_assumptions_produce_inactive_exact_preview(self):
        plan = g.build_plan(g.load_protocol())
        source = g.ROOT / "README.md"
        source_ref = {"path": "README.md", "sha256": g.file_hash(source)}
        now = datetime.now(timezone.utc)
        payload = {
            "schema": e.SCHEMA, "producer": "trusted-budget-observer",
            "protocol_sha256": g.FROZEN_PROTOCOL_SHA256,
            "plan_sha256": g.plan_hash(plan),
            "issued_at": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(days=1)).isoformat(),
            "budget": {"currency_cap_usd": 1, "token_cap": 20_000,
                       "wall_seconds_cap": 1_000},
            "route_prices": {route: {"input_usd_per_million": 1,
                                     "output_usd_per_million": 1,
                                     "source": source_ref}
                             for route in plan["routes"]},
            "route_stratum_assumptions": {
                route + "|" + stratum: {"input_tokens_cap": 10,
                                        "output_tokens_cap": 10,
                                        "wall_seconds_cap": 2,
                                        "wall_samples_seconds": [1] * 20}
                for route in plan["routes"] for stratum in e.STRATA},
        }
        key = b"synthetic-budget-preview-unit-test-key-0123456789"
        sealed = {**payload, "mac": hmac.new(key, g.canonical(payload), hashlib.sha256).hexdigest()}
        with tempfile.TemporaryDirectory(prefix="cg-budget-preview-") as temp:
            assumptions_path = Path(temp) / "assumptions.json"
            key_path = Path(temp) / "key.bin"
            assumptions_path.write_text(json.dumps(sealed))
            key_path.write_bytes(key)
            key_path.chmod(0o600)
            loaded, digest = e.load_assumptions(assumptions_path, key_path, plan)
            report = e.preview(plan, loaded, digest, None)
        self.assertEqual(report["status"], "inactive_preview")
        self.assertFalse(report["budget_authorized"])
        self.assertEqual(report["authorized_candidate_calls"], 0)
        self.assertEqual(report["token_cap"], 10_140)
        self.assertEqual(report["expected_wall_seconds"], 507)
        self.assertEqual(report["p90_wall_seconds"], 507)


if __name__ == "__main__":
    unittest.main()
