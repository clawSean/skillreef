#!/usr/bin/env python3
"""Regression test for the additive Directional-9 v2 static validator."""

from __future__ import annotations

import json
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "resources" / "clawosseum-runtime" / "scripts" / "validate_directional_suite_v2.py"


class DirectionalV2StaticValidatorTests(unittest.TestCase):
    def test_current_manifest_passes_static_contract(self) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR)],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["status"], "passed")
        self.assertEqual(receipt["v2_tasks"], 9)
        self.assertGreater(receipt["v2_components"], 0)
        self.assertEqual(receipt["v2_grader_locks"], 1)

    def test_legacy_and_research_verifier_source_drift_fails_closed(self) -> None:
        spec = importlib.util.spec_from_file_location("directional_static_validator", VALIDATOR)
        validator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validator)
        for drifted in ("scripts/grade_directional_case.py",
                        "graders/d9v2-t3-web-research-and-cite/verify.py"):
            with self.subTest(drifted=drifted), tempfile.TemporaryDirectory(prefix="clawgauge-lock-drift-") as temp:
                copied = Path(temp)
                for relative in validator.LOCKS | validator.V2_LOCKS:
                    target = copied / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(validator.ROOT / relative, target)
                with (copied / drifted).open("ab") as output:
                    output.write(b"\n# adversarial source drift\n")
                with patch.object(validator, "ROOT", copied), self.assertRaisesRegex(AssertionError, drifted):
                    validator.validate()


if __name__ == "__main__":
    unittest.main()
