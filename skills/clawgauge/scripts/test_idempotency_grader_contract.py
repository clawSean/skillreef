#!/usr/bin/env python3
"""Regression tests for the public idempotency grading contract."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parent.parent
RUNTIME = SKILL / "resources" / "clawosseum-runtime"
CASE = RUNTIME / "agent-workspace" / "cases" / "cd-fa-py-idempotency"
GRADER = RUNTIME / "graders" / "cd-fa-py-idempotency-v2"


class IdempotencyGraderContractTests(unittest.TestCase):
    def test_conflict_message_is_not_part_of_public_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="clawgauge-idempotency-contract-") as temp:
            candidate = Path(temp) / "candidate"
            shutil.copytree(CASE, candidate)
            package = candidate / "src" / "parcel_commands"
            for source in (GRADER / "calibration" / "service-table").glob("*.py"):
                shutil.copyfile(source, package / source.name)

            service = package / "service.py"
            text = service.read_text(encoding="utf-8")
            old = "raise IdempotencyConflict()"
            self.assertEqual(text.count(old), 1)
            service.write_text(
                text.replace(old, 'raise IdempotencyConflict("informative conflict")'),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(GRADER / "verify.py"),
                    "--candidate-root",
                    str(candidate),
                ],
                cwd=SKILL,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
