#!/usr/bin/env python3
"""Focused lane-C structural and candidate-visibility regression tests."""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
RUNTIME = SKILL / "resources" / "clawosseum-runtime"
CARDS = ("cd-rm-ts-callback-promise", "cd-dc-py-retry-classifier")


def verifier(card: str):
    name = "verify_pipeline.py" if card.startswith("cd-rm") else "verify_retry.py"
    file = RUNTIME / "graders" / card / name
    spec = importlib.util.spec_from_file_location(card.replace("-", "_"), file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExpansionCIsolationTests(unittest.TestCase):
    def test_private_grader_material_not_in_candidate_seed(self):
        for card in CARDS:
            seed = RUNTIME / "agent-workspace" / "cases" / card
            grader = RUNTIME / "graders" / card
            self.assertFalse(grader.is_relative_to(seed))
            self.assertFalse(any(path.name.startswith(("check_", "verify_", "mutant-", "reference", "alternative"))
                                 for path in seed.rglob("*")))
            hashes = json.loads((grader / "seed_hashes.json").read_text())
            self.assertEqual(set(hashes), {path.relative_to(seed).as_posix() for path in seed.rglob("*") if path.is_file()})

    def test_frozen_file_tamper_and_symlink_rejected(self):
        for card in CARDS:
            seed = RUNTIME / "agent-workspace" / "cases" / card
            module = verifier(card)
            with tempfile.TemporaryDirectory(prefix="cg-expansion-c-test-") as temp:
                candidate = Path(temp) / card
                shutil.copytree(seed, candidate)
                self.assertTrue(module.safe_candidate(candidate)[0])
                frozen = "package.json" if card.startswith("cd-rm") else "ci/trace.txt"
                (candidate / frozen).write_text("tampered\n")
                self.assertFalse(module.safe_candidate(candidate)[0])
                shutil.copyfile(seed / frozen, candidate / frozen)
                source = "src/pipeline.ts" if card.startswith("cd-rm") else "src/harbor_client/client.py"
                (candidate / source).unlink()
                (candidate / source).symlink_to(seed / source)
                self.assertFalse(module.safe_candidate(candidate)[0])


if __name__ == "__main__":
    unittest.main()
