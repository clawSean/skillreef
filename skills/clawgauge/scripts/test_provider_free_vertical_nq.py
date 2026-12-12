"""Public Directional vertical CLI must stop before any production launch."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("v2_provider_free_vertical.py")


class ProviderFreeVerticalNQTests(unittest.TestCase):
    def test_default_reports_nine_nq_null_zero_launches(self):
        with tempfile.TemporaryDirectory(prefix="cg-vertical-default-") as temp:
            output = Path(temp) / "report"
            process = subprocess.run([sys.executable, str(SCRIPT), "--out", str(output)],
                                     capture_output=True, text=True, timeout=30)
            self.assertEqual(process.returncode, 0, process.stderr)
            result = json.loads(process.stdout)
            self.assertEqual(json.loads((output / "summary.json").read_text()), result)
            self.assertEqual(result["production_not_qualified_tasks"], 9)
            self.assertIsNone(result["quality_score"])
            self.assertEqual(result["model_calls"], 0)
            self.assertEqual(result["production_candidate_launches"], 0)
            self.assertEqual(result["production_service_starts"], 0)
            self.assertEqual(result["production_verifier_starts"], 0)
            self.assertEqual(result["production_components_launched"], 0)
            self.assertTrue(all(row["status"] == "not_qualified" and row["score"] is None
                                and row["components"] == [] for row in result["production_tasks"].values()))


if __name__ == "__main__":
    unittest.main()
