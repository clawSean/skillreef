#!/usr/bin/env python3
"""Provider-free qualification test for Coding-Depth D1."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

VALIDATOR = Path(__file__).resolve().parents[1] / "resources/clawosseum-runtime/scripts/validate_coding_depth_dev.py"
spec = importlib.util.spec_from_file_location("validate_coding_depth_dev", VALIDATOR)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class CodingDepthD1Tests(unittest.TestCase):
    def test_seed_solutions_wrong_fixes_and_integrity(self):
        result = module.validate()
        self.assertEqual(result["local_repo_root_pytest"], "passed")
        self.assertEqual(result["repeated_grading"], "identical")
        self.assertEqual(result["variants"]["no-op"]["status"], "failed")
        self.assertEqual(result["variants"]["package-data-only"]["status"], "failed")
        self.assertEqual(result["variants"]["package-relative-only"]["status"], "failed")
        self.assertEqual(result["variants"]["package-relative-and-data"]["status"], "passed")
        self.assertEqual(result["variants"]["embedded-routes"]["status"], "passed")


if __name__ == "__main__":
    unittest.main()
