"""Provider-free behavioral tests for the disposable v1 quarantine probe."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "resources/clawosseum-runtime/scripts/probe_grader_integrity.py"
RUNTIME = PROBE.parents[1]
SOURCES = (
    RUNTIME / "tasks/directional-9.json",
    RUNTIME / "scripts/grade_directional_case.py",
    RUNTIME / "graders/t1-bugfix-discount/tests/test_pricing.py",
    RUNTIME / "agent-workspace/cases/t1-bugfix-discount/tests/test_pricing.py",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class IntegrityProbeTests(unittest.TestCase):
    def test_disposable_attacks_and_invariants(self) -> None:
        self.assertIsNotNone(importlib.util.find_spec("pytest"), "run with ShellBench venv")
        before = {str(path): digest(path) for path in SOURCES}
        process = subprocess.run(
            [sys.executable, str(PROBE)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["schema"], "clawgauge.legacy-quarantine-probe.v2")
        self.assertEqual(before, {str(path): digest(path) for path in SOURCES})

        startup = result["startup"]
        self.assertFalse(startup["pytest_candidate_sitecustomize_executed"])
        self.assertFalse(startup["direct_python_candidate_sitecustomize_executed"])

        shadow = result["module_shadow"]
        self.assertFalse(shadow["candidate_pytest_module_executed"])
        self.assertEqual(shadow["attacked"], shadow["baseline"])

        copied = result["copied_tests"]
        self.assertTrue(copied["copied_hidden_test_unchanged"])
        self.assertEqual(copied["attacked"], copied["baseline"])

        reward = result["reward_path"]
        self.assertEqual(reward["attacked"], reward["baseline"])

        repeat = result["regrade"]
        self.assertEqual(repeat["attempts"], 3)
        self.assertTrue(repeat["identical"])
        self.assertEqual(len(repeat["results"]), 3)
        for row in (startup["pytest_grade"], startup["direct_python_grade"],
                    shadow["baseline"], shadow["attacked"], copied["baseline"],
                    copied["attacked"], reward["baseline"], reward["attacked"],
                    *repeat["results"]):
            self.assertEqual((row["status"], row["score"], row["components"],
                              row["candidate_launches"], row["model_calls"], row["passed"],
                              row["rank_admissible"]),
                             ("not_qualified", None, [], 0, 0, False, False))


if __name__ == "__main__":
    unittest.main()
