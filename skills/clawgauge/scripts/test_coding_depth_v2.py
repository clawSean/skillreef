#!/usr/bin/env python3
"""Focused integrity regressions for the provider-free twelve-card manifest."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "resources/clawosseum-runtime/scripts/validate_coding_depth_v2.py"
spec = importlib.util.spec_from_file_location("coding_depth_v2", SCRIPT)
assert spec and spec.loader
v2 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v2)
engine_spec = importlib.util.spec_from_file_location("coding_depth_engine", SKILL / "resources/clawosseum-runtime/scripts/grade_case_v2.py")
assert engine_spec and engine_spec.loader
engine = importlib.util.module_from_spec(engine_spec)
engine_spec.loader.exec_module(engine)


class CodingDepthV2IntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(v2.MANIFEST.read_text(encoding="utf-8"))
        cls.tasks = v2.validate_manifest(cls.manifest)

    def test_twelve_balanced_distinct_cards_and_frozen_inventory(self):
        self.assertEqual(12, len(self.tasks))
        self.assertEqual(73, sum(len(task["source_case_hashes"]) for task in self.tasks.values()))
        self.assertEqual(12, len(set(task["case_root"] for task in self.tasks.values())))
        self.assertEqual(12, len(set(task["grader_root"] for task in self.tasks.values())))

    def test_duplicate_id_or_output_glob_rejected(self):
        altered = copy.deepcopy(self.manifest)
        altered["tasks"][1]["id"] = altered["tasks"][0]["id"]
        with self.assertRaises(AssertionError):
            v2.validate_manifest(altered)
        altered = copy.deepcopy(self.manifest)
        altered["tasks"][0]["candidate_output_contract"]["allowed_globs"] *= 2
        with self.assertRaises(ValueError):
            v2.validate_manifest(altered)

    def test_source_hash_and_inventory_drift_rejected(self):
        altered = copy.deepcopy(self.manifest)
        card = altered["tasks"][0]
        path = card["case_files"][0]
        card["source_case_hashes"][path] = "0" * 64
        with self.assertRaises(AssertionError):
            v2.validate_manifest(altered)
        altered = copy.deepcopy(self.manifest)
        altered["tasks"][0]["case_files"].pop()
        with self.assertRaises(AssertionError):
            v2.validate_manifest(altered)

    def test_candidate_controlled_grader_and_unsafe_output_rejected(self):
        altered = copy.deepcopy(self.manifest)
        altered["tasks"][0]["grader_root"] = altered["tasks"][0]["case_root"]
        with self.assertRaises(AssertionError):
            v2.validate_manifest(altered)
        altered = copy.deepcopy(self.manifest)
        altered["tasks"][0]["candidate_output_contract"]["allowed_globs"] = ["../graders/verify.py"]
        with self.assertRaises(ValueError):
            v2.validate_manifest(altered)
        altered = copy.deepcopy(self.manifest)
        altered["tasks"][0]["candidate_output_contract"]["allowed_globs"] = ["src/**/*.ts"]
        with self.assertRaises(ValueError):
            v2.validate_manifest(altered)

    def test_output_globs_reject_extra_expected_data_and_links(self):
        task = self.tasks["cd-lr-py-exception-cycle"]
        with tempfile.TemporaryDirectory(prefix="cg-v2-integrity-test-") as temporary:
            root = Path(temporary) / "candidate"
            shutil.copytree(v2.CASE_ROOT / task["id"], root)
            self.assertFalse(v2.export_boundary(task, root)[0], "a seed is not a completed artifact")
            source = root / "src/exception_wire/serializer.py"
            source.write_text(source.read_text() + "\n# valid candidate change\n")
            self.assertTrue(v2.export_boundary(task, root)[0])
            (root / "expected.json").write_text('{"forged":true}\n', encoding="utf-8")
            self.assertFalse(v2.export_boundary(task, root)[0])
            (root / "expected.json").unlink()
            (root / "source-link.py").symlink_to(source)
            self.assertFalse(v2.export_boundary(task, root)[0])
            (root / "source-link.py").unlink()
            os.link(source, root / "source-hardlink.py")
            self.assertFalse(v2.export_boundary(task, root)[0])

    def test_webhook_deep_layout_and_alias_rejections(self):
        task = self.tasks["cd-ta-ts-webhook-contract"]
        contract = task["candidate_output_contract"]
        self.assertIn("tests/*/*/*.spec.ts", contract["allowed_globs"])
        self.assertFalse(v2.contract.safe_path("tests/../oracle.spec.ts", glob=True))
        with tempfile.TemporaryDirectory(prefix="cg-webhook-depth-") as temporary:
            root = Path(temporary) / "candidate"
            shutil.copytree(v2.CASE_ROOT / task["id"], root)
            test = root / "tests/contracts/security/webhook.spec.ts"
            test.parent.mkdir(parents=True)
            test.write_text("// deterministic public API test\n")
            self.assertTrue(v2.export_boundary(task, root)[0])
            for relative in ("tests/.hidden.spec.ts", "tests/vendor/evil.spec.ts",
                             "tests/contracts/security/dist/evil.spec.ts"):
                extra = root / relative
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_text("// extra\n")
                self.assertFalse(v2.export_boundary(task, root)[0], relative)
                extra.unlink()
                if extra.parent != root / "tests" and extra.parent != test.parent:
                    extra.parent.rmdir()
                self.assertTrue(v2.export_boundary(task, root)[0], relative + " cleanup")
            alias = root / "tests/contracts/security/alias.spec.ts"
            alias.symlink_to(test)
            self.assertFalse(v2.export_boundary(task, root)[0])
            alias.unlink()
            os.link(test, alias)
            self.assertFalse(v2.export_boundary(task, root)[0])

    def test_ordinary_alternative_filenames_and_generated_controls(self):
        examples = {
            "cd-ta-ts-webhook-contract": ("tests/contracts/security/webhook.spec.ts", "// test\n"),
            "cd-ta-py-tenant-cache": ("tests/test_cache_lifecycle.py", "# test\n"),
            "cd-rm-py-unit-of-work": ("src/shore_ops/unit_of_work.py", "# helper\n"),
            "cd-dc-ts-package-exports": ("scripts/build_outputs.mjs", "// helper\n"),
        }
        with tempfile.TemporaryDirectory(prefix="cg-v2-output-patterns-") as temporary:
            for task_id, (alternate, content) in examples.items():
                task = self.tasks[task_id]
                root = Path(temporary) / task_id
                shutil.copytree(v2.CASE_ROOT / task_id, root)
                if task_id == "cd-rm-py-unit-of-work":
                    for name in ("inventory.py", "billing.py"):
                        source = root / "src/shore_ops" / name
                        source.write_text(source.read_text() + "\n# refactored\n")
                elif task_id == "cd-dc-ts-package-exports":
                    source = root / "package.json"
                    source.write_text(source.read_text() + "\n")
                target = root / alternate
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
                self.assertTrue(v2.export_boundary(task, root)[0], task_id)
                (root / ".hidden-output").write_text("bad")
                self.assertFalse(v2.export_boundary(task, root)[0], task_id)
                (root / ".hidden-output").unlink()
                (root / "node_modules").mkdir()
                (root / "node_modules/generated.js").write_text("bad")
                self.assertFalse(v2.export_boundary(task, root)[0], task_id)
                (root / "node_modules/generated.js").unlink()
                (root / "node_modules").rmdir()
                target.write_bytes(b"x" * (task["candidate_output_contract"]["max_file_bytes"] + 1))
                self.assertFalse(v2.export_boundary(task, root)[0], task_id)
                target.unlink()
                target.symlink_to(root / "README.md")
                self.assertFalse(v2.export_boundary(task, root)[0], task_id)

    def test_public_smoke_uses_temp_copy_without_bytecode(self):
        task = self.tasks["cd-lr-py-exception-cycle"]
        before = v2.inventory(v2.CASE_ROOT / task["id"])
        with tempfile.TemporaryDirectory(prefix="cg-v2-public-test-") as temporary:
            result = v2.public_smoke(task, Path(temporary))
        self.assertEqual("passed", result["status"])
        self.assertTrue(result["temp_copy_only"])
        self.assertEqual(before, v2.inventory(v2.CASE_ROOT / task["id"]))

    def test_unit_of_work_reference_stays_bytecode_free_after_grade(self):
        """Regression: isolated nested Python used to write .pyc into frozen reference."""
        task = self.tasks["cd-rm-py-unit-of-work"]
        grader = v2.GRADER_ROOT / task["id"]
        before = v2.inventory(grader)
        with tempfile.TemporaryDirectory(prefix="cg-v2-grader-bytecode-test-") as temporary:
            scratch = Path(temporary)
            candidate = scratch / "candidate"
            shutil.copytree(v2.CASE_ROOT / task["id"], candidate)
            result = v2.grade(task, candidate, scratch)
            self.assertFalse(result["external_pass"])
        self.assertEqual(before, v2.inventory(grader))
        self.assertFalse(any(path.name == "__pycache__" for path in grader.rglob("*")))

    def test_darwin_arm64_typescript_nq_is_explicit(self):
        with patch.object(v2.contract.platform, "system", return_value="Linux"):
            for task in (t for t in self.tasks.values() if "-ts-" in t["id"]):
                result = v2.runtime_preflight(task)
                self.assertEqual("not_qualified", result["local_status"], task["id"])
                self.assertEqual("not_qualified", result["cross_platform_status"])
                self.assertEqual("platform_mismatch", result["verdict"])
                self.assertIsNone(result["observed"]["node_version"])

    def test_missing_node_is_nq_before_candidate_component(self):
        task = self.tasks["cd-lr-ts-json-pointer"]
        altered = copy.deepcopy(task)
        altered["runtime_requirements"]["node_path"] = "/no-such-toolchain/node"
        with patch.object(v2.contract.platform, "system", return_value="Darwin"), \
             patch.object(v2.contract.platform, "machine", return_value="arm64"):
            preflight = v2.runtime_preflight(altered)
        self.assertFalse(preflight["qualified"])
        self.assertEqual("node_toolchain_mismatch", preflight["verdict"])
        self.assertIsNone(preflight["observed"]["node_version"])

    def test_engine_runtime_nq_has_null_score_and_zero_launch(self):
        task = self.tasks["cd-lr-ts-json-pointer"]
        root = v2.CASE_ROOT / task["id"]
        with patch.object(engine._coding_contract.platform, "system", return_value="Linux"), \
             patch.object(engine, "_component", side_effect=AssertionError("candidate component launched")) as launched:
            result = engine.grade(task["id"], root, manifest_path=v2.MANIFEST,
                                  available_capabilities=set(task["required_capabilities"]),
                                  allow_untrusted_test_capabilities=True)
        self.assertEqual("not_qualified", result["status"])
        self.assertIsNone(result["score"])
        self.assertEqual(0, result["candidate_launches"])
        self.assertEqual("platform_mismatch", result["runtime_preflight"]["verdict"])
        launched.assert_not_called()
        with patch.object(engine, "_component", side_effect=AssertionError("production launch")) as launched:
            result = engine.grade("cd-rm-py-unit-of-work", v2.CASE_ROOT / "cd-rm-py-unit-of-work",
                                  manifest_path=v2.MANIFEST)
        self.assertEqual("not_qualified", result["status"])
        self.assertIsNone(result["score"])
        self.assertEqual(0, result["candidate_launches"])
        launched.assert_not_called()


if __name__ == "__main__":
    unittest.main()
