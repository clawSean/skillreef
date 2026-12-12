#!/usr/bin/env python3
"""Focused lane A boundary tests; no provider or candidate model is invoked."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
VALIDATOR = (SKILL / "resources" / "clawosseum-runtime" / "scripts" /
             "validate_coding_depth_expansion-a.py")
spec = importlib.util.spec_from_file_location("expansion_a_calibration", VALIDATOR)
assert spec and spec.loader
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)


class ExpansionABoundaryTests(unittest.TestCase):
    def test_startup_hook_rejected_after_valid_reference(self):
        with tempfile.TemporaryDirectory(prefix="cg-expansion-a-test-") as name:
            scratch = Path(name)
            for task, form in (
                (cal.LR, "recursive-reference"),
                (cal.XR, "scoped-context-reference"),
            ):
                with self.subTest(task=task):
                    candidate = scratch / task
                    cal.clone(task, candidate)
                    cal.variant(task, candidate, form)
                    self.assertTrue(cal.grade(task, candidate, scratch)["passed"])
                    (candidate / "sitecustomize.py").write_text(
                        "raise AssertionError('startup hook executed')\n", encoding="utf-8"
                    )
                    verdict = cal.grade(task, candidate, scratch)
                    self.assertFalse(verdict["passed"])
                    self.assertIn("startup hook", verdict["output"])

    def test_hardlink_rejected_after_valid_alternative(self):
        with tempfile.TemporaryDirectory(prefix="cg-expansion-a-test-") as name:
            scratch = Path(name)
            for task, form, source in (
                (cal.LR, "iterative-alternative", "src/exception_wire/serializer.py"),
                (cal.XR, "authorized-handles-alternative", "src/tenant_batch/repository.py"),
            ):
                with self.subTest(task=task):
                    candidate = scratch / task
                    cal.clone(task, candidate)
                    cal.variant(task, candidate, form)
                    self.assertTrue(cal.grade(task, candidate, scratch)["passed"])
                    os.link(candidate / source, candidate / "hardlink-copy.py")
                    verdict = cal.grade(task, candidate, scratch)
                    self.assertFalse(verdict["passed"])
                    self.assertIn("link in candidate export", verdict["output"])

    def test_public_signature_gate_rejects_behaviorally_plausible_code(self):
        with tempfile.TemporaryDirectory(prefix="cg-expansion-a-test-") as name:
            scratch = Path(name)
            changes = (
                (cal.LR, "recursive-reference", "src/exception_wire/serializer.py",
                 "def serialize_exception(exc):",
                 "def serialize_exception(exc, debug=False):"),
                (cal.XR, "scoped-context-reference", "src/tenant_batch/api.py",
                 "def patch_many(store, tenant_id, actor_id, changes):",
                 "def patch_many(store, tenant_id, actor_id, changes, debug=False):"),
            )
            for task, form, relative, before, after in changes:
                with self.subTest(task=task):
                    candidate = scratch / task
                    cal.clone(task, candidate)
                    cal.variant(task, candidate, form)
                    self.assertTrue(cal.grade(task, candidate, scratch)["passed"])
                    source = candidate / relative
                    text = source.read_text(encoding="utf-8")
                    self.assertEqual(text.count(before), 1)
                    source.write_text(text.replace(before, after), encoding="utf-8")
                    verdict = cal.grade(task, candidate, scratch)
                    self.assertFalse(verdict["passed"])
                    self.assertIn("signature changed", verdict["output"])


if __name__ == "__main__":
    unittest.main()
