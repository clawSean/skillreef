#!/usr/bin/env python3
"""Focused lane-B fixture and calibration tests; no provider or candidate calls."""

import importlib.util
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "resources/clawosseum-runtime/scripts/validate_coding_depth_expansion-b.py"
spec = importlib.util.spec_from_file_location("expansion_b", SCRIPT)
assert spec and spec.loader
lane = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lane)


class ExpansionBTests(unittest.TestCase):
    def test_unique_external_trees_and_explicit_budget(self):
        for task in (lane.TS, lane.PY):
            case = lane.CASES[task]
            grader = lane.GRADERS[task]
            self.assertFalse(grader.resolve().is_relative_to(case.resolve()))
            self.assertNotIn("/graders/", (case / "README.md").read_text())
            readme = (case / "README.md").read_text().lower()
            self.assertIn("budget", readme)
            self.assertIn("no", readme)

    def test_calibration_regrades_and_claim_boundary(self):
        report = lane.validate()
        self.assertEqual(48, report["grade_executions"])
        self.assertEqual(16, report["decisive_artifacts"])
        self.assertIn("zero candidate-agent/model/provider calls", report["claim_boundary"])
        for task in (lane.TS, lane.PY):
            variants = report["variants"][task]
            self.assertEqual("failed", variants["untouched-seed"]["verdict"])
            self.assertEqual(2, sum(1 for entry in variants.values()
                                    if entry.get("expected_pass") is True))
            self.assertTrue(all(entry["three_regrades_byte_identical"]
                                for entry in variants.values()))


if __name__ == "__main__":
    unittest.main()
