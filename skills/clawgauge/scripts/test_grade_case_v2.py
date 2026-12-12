#!/usr/bin/env python3
"""Provider-free contract tests for the additive v2 grader."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "resources/clawosseum-runtime/scripts/grade_case_v2.py"
spec = importlib.util.spec_from_file_location("grade_case_v2", ENGINE)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class GradeV2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="grade-v2-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tasks = self.root / "tasks"
        self.tasks.mkdir()
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        self.grader = self.root / "graders" / "sample"
        self.grader.mkdir(parents=True)
        self.manifest = self.tasks / "manifest.json"
        self.components = []
        self.required = []
        self.threshold = 0.5

    def write_manifest(self) -> None:
        self.manifest.write_text(json.dumps({
            "schema": "clawgauge.manifest.v2", "suite_id": "test-v2",
            "tasks": [{"id": "sample", "required_capabilities": self.required,
                       "passing_threshold": self.threshold, "grade_components": self.components}],
        }), encoding="utf-8")

    def grade(self, capabilities=()):
        self.write_manifest()
        return module.grade("sample", self.candidate, manifest_path=self.manifest,
                            available_capabilities=set(capabilities),
                            allow_untrusted_test_capabilities=True)

    def evidence(self, name, schema, payload, *, inside_candidate=False):
        location = (self.candidate if inside_candidate else self.root / "host-evidence")
        location.mkdir(exist_ok=True)
        path = location / name
        path.write_text(json.dumps({"schema": schema, "suite_id": "test-v2",
                                    "task_id": "sample", "run_id": "run-1", **payload}), encoding="utf-8")
        return path

    def trusted_grade(self, receipt=None, attestation=None, *, run_id="run-1"):
        self.write_manifest()
        return module.grade("sample", self.candidate, manifest_path=self.manifest, run_id=run_id,
                            capability_receipt_path=receipt, attestation_path=attestation)

    def test_host_receipt_binding_and_candidate_forgery(self):
        self.required = ["browser.host_loopback"]
        self.components = [{"id": "ok", "role": "gate", "kind": "file_exists", "path": "ok"}]
        receipt = self.evidence("cap.json", module.CAPABILITY_RECEIPT_SCHEMA,
                                {"capabilities": ["browser.host_loopback"]})
        self.assertEqual(self.trusted_grade(receipt)["status"], "failed")
        forged = self.evidence("forged.json", module.CAPABILITY_RECEIPT_SCHEMA,
                               {"capabilities": ["browser.host_loopback"]}, inside_candidate=True)
        self.assertEqual(self.trusted_grade(forged)["status"], "verifier_error")
        alias = self.root / "host-evidence" / "alias.json"
        alias.symlink_to(forged)
        self.assertEqual(self.trusted_grade(alias)["status"], "verifier_error")
        candidate_alias = self.candidate / "host-alias.json"
        candidate_alias.symlink_to(receipt)
        self.assertEqual(self.trusted_grade(candidate_alias)["status"], "verifier_error")
        for key, wrong in (("suite_id", "wrong-suite"), ("task_id", "wrong-task"), ("run_id", "wrong-run")):
            data = json.loads(receipt.read_text())
            data[key] = wrong
            receipt.write_text(json.dumps(data))
            self.assertEqual(self.trusted_grade(receipt)["status"], "verifier_error")
            data[key] = {"suite_id": "test-v2", "task_id": "sample", "run_id": "run-1"}[key]
            receipt.write_text(json.dumps(data))
        data = json.loads(receipt.read_text())
        data["extra"] = 1
        receipt.write_text(json.dumps(data))
        self.assertEqual(self.trusted_grade(receipt)["status"], "verifier_error")
        del data["extra"]
        data["capabilities"] = ["browser.host_loopback", "browser.host_loopback"]
        receipt.write_text(json.dumps(data))
        self.assertEqual(self.trusted_grade(receipt)["status"], "verifier_error")
        self.assertEqual(self.trusted_grade(Path("relative.json"))["status"], "verifier_error")

    def test_missing_capability_short_circuits_without_verifier(self):
        self.required = ["delegate.spawn"]
        self.components = [{"id": "danger", "role": "gate", "kind": "command",
                            "argv": [sys.executable, "-c", "open('executed','w').close()"]}]
        receipt = self.evidence("cap.json", module.CAPABILITY_RECEIPT_SCHEMA, {"capabilities": []})
        result = self.trusted_grade(receipt)
        self.assertEqual((result["status"], result["score"], result["components"]),
                         ("not_qualified", None, []))
        self.assertFalse((self.grader / "executed").exists())
        self.assertEqual(result["missing_capabilities"], ["delegate.spawn"])
        self.assertEqual(self.trusted_grade()["status"], "not_qualified")

    def test_attestation_absent_failed_passed_and_binding(self):
        self.components = [{"id": "used", "role": "gate", "kind": "attestation",
                            "predicate": "browser.host_loopback", "minimum": 2},
                           {"id": "diag", "role": "diagnostic", "kind": "attestation",
                            "predicate": "research.loopback_http", "minimum": 1}]
        self.assertEqual(self.trusted_grade()["status"], "failed")
        path = self.evidence("trajectory.json", module.ATTESTATION_SCHEMA,
                             {"predicates": {"browser.host_loopback": 1}})
        result = self.trusted_grade(attestation=path)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["components"][0]["observed"], 1)
        data = json.loads(path.read_text())
        data["predicates"]["browser.host_loopback"] = 2
        path.write_text(json.dumps(data))
        self.assertEqual(self.trusted_grade(attestation=path)["status"], "passed")
        self.assertEqual(self.trusted_grade(attestation=path), self.trusted_grade(attestation=path))
        for key in ("suite_id", "task_id", "run_id"):
            changed = json.loads(path.read_text())
            changed[key] = "mismatch"
            path.write_text(json.dumps(changed))
            self.assertEqual(self.trusted_grade(attestation=path)["status"], "verifier_error")
            changed[key] = data[key]
            path.write_text(json.dumps(changed))
        forged = self.evidence("trajectory.json", module.ATTESTATION_SCHEMA,
                               {"predicates": {"browser.host_loopback": 100}}, inside_candidate=True)
        self.assertEqual(self.trusted_grade(attestation=forged)["status"], "verifier_error")
        invalid = json.loads(path.read_text())
        invalid["predicates"]["browser.host_loopback"] = True
        path.write_text(json.dumps(invalid))
        self.assertEqual(self.trusted_grade(attestation=path)["status"], "verifier_error")
        invalid["predicates"]["browser.host_loopback"] = 2
        invalid["extra"] = "unexpected"
        path.write_text(json.dumps(invalid))
        self.assertEqual(self.trusted_grade(attestation=path)["status"], "verifier_error")

    def test_raw_capability_requires_test_flag_and_is_labeled(self):
        self.required = ["fs.read"]
        self.components = [{"id": "ok", "role": "gate", "kind": "file_exists", "path": "ok"}]
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "test-only"):
            module.grade("sample", self.candidate, manifest_path=self.manifest,
                         available_capabilities={"fs.read"})
        self.assertEqual(self.grade({"fs.read"})["capability_source"], "untrusted_test_assertion")
        cli = subprocess.run([sys.executable, str(ENGINE), "--manifest", str(self.manifest),
                              "--task", "sample", "--candidate-root", str(self.candidate),
                              "--capability", "fs.read"], capture_output=True, text=True)
        self.assertNotEqual(cli.returncode, 0)
        self.assertIn("--allow-untrusted-test-capabilities", cli.stderr)
        cli = subprocess.run([sys.executable, str(ENGINE), "--manifest", str(self.manifest),
                              "--task", "sample", "--candidate-root", str(self.candidate),
                              "--capability", "fs.read", "--allow-untrusted-test-capabilities"],
                             capture_output=True, text=True)
        self.assertEqual(json.loads(cli.stdout)["capability_source"], "untrusted_test_assertion")

    def test_attestation_manifest_validation(self):
        self.components = [{"id": "a", "role": "score", "kind": "attestation",
                            "predicate": "browser.host_loopback", "minimum": 1, "weight": 1}]
        with self.assertRaisesRegex(ValueError, "gate or diagnostic"):
            self.grade()
        self.components[0]["role"] = "gate"
        del self.components[0]["weight"]
        self.components[0]["path"] = "attestation.json"
        with self.assertRaisesRegex(ValueError, "cannot read paths"):
            self.grade()
        del self.components[0]["path"]
        self.components[0]["minimum"] = True
        with self.assertRaisesRegex(ValueError, "minimum"):
            self.grade()

    def test_weighted_score_is_not_implicit_gate_and_threshold_is_explicit(self):
        (self.candidate / "yes").write_text("ok")
        self.components = [
            {"id": "yes", "role": "score", "kind": "file_exists", "path": "yes", "weight": 3},
            {"id": "no", "role": "score", "kind": "file_exists", "path": "no", "weight": 1},
        ]
        self.threshold = 0.75
        result = self.grade()
        self.assertEqual((result["status"], result["score"]), ("passed", 0.75))
        self.threshold = 0.76
        self.assertEqual(self.grade()["status"], "failed")

    def test_hard_gate_and_diagnostic_roles(self):
        (self.candidate / "score").touch()
        self.components = [
            {"id": "score", "role": "score", "kind": "file_exists", "path": "score", "weight": 1},
            {"id": "gate", "role": "gate", "kind": "file_exists", "path": "gate"},
            {"id": "note", "role": "diagnostic", "kind": "file_exists", "path": "note"},
        ]
        result = self.grade()
        self.assertEqual((result["status"], result["score"]), ("failed", 1.0))
        (self.candidate / "gate").touch()
        result = self.grade()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["components"][-1]["status"], "failed")
        self.components[-1] = {"id": "note", "role": "diagnostic", "kind": "command", "argv": ["no-such-diagnostic-verifier"]}
        result = self.grade()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["components"][-1]["status"], "verifier_error")

    def test_missing_capability_is_not_qualified_and_does_not_execute(self):
        self.required = ["browser", "typescript"]
        self.components = [{"id": "danger", "role": "gate", "kind": "command",
                            "argv": [sys.executable, "-c", "open('executed', 'w').close()"]}]
        result = self.grade({"browser"})
        self.assertEqual(result["status"], "not_qualified")
        self.assertEqual(result["missing_capabilities"], ["typescript"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["score"])
        self.assertFalse((self.grader / "executed").exists())

    def test_timeout_is_distinct_from_startup_verifier_error(self):
        self.components = [{"id": "slow", "role": "score", "kind": "command", "weight": 1,
                            "argv": [sys.executable, "-c", "import time; time.sleep(2)"],
                            "timeout_seconds": 0.05}]
        result = self.grade()
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["components"][0]["error"], "component timeout")
        self.components[0]["argv"] = ["certainly-no-such-v2-verifier"]
        self.assertEqual(self.grade()["status"], "verifier_error")
        self.components[0]["argv"] = [sys.executable, "-c", "raise SystemExit(7)"]
        result = self.grade()
        self.assertEqual((result["status"], result["components"][0]["exit_code"]), ("failed", 7))

    def test_python_isolated_startup_explicit_candidate_and_env_cwd(self):
        (self.candidate / "poison.py").write_text("raise RuntimeError('imported candidate')")
        (self.candidate / "sitecustomize.py").write_text(
            "from pathlib import Path\nPath(__file__).with_name('startup-marker').write_text('executed')\n"
        )
        (self.candidate / "pytest.py").write_text(
            "from pathlib import Path\nPath(__file__).with_name('shadow-marker').write_text('executed')\n"
        )
        (self.grader / "check.py").write_text(
            "import argparse, os, pathlib, sys\n"
            "p=argparse.ArgumentParser(); p.add_argument('--candidate-root', required=True); a=p.parse_args()\n"
            "assert pathlib.Path.cwd() == pathlib.Path(__file__).resolve().parent\n"
            "candidate=pathlib.Path(a.candidate_root).resolve()\n"
            "assert candidate.is_dir()\n"
            "assert os.getenv('CLAWGAUGE_TEST_SECRET') is None\n"
            "assert candidate.as_posix() not in sys.path\n"
            "assert sys.flags.isolated == 1\n"
            "assert not (candidate / 'startup-marker').exists()\n"
            "assert not (candidate / 'shadow-marker').exists()\n", encoding="utf-8")
        self.components = [{"id": "py", "role": "gate", "kind": "python", "path": "check.py"}]
        old = os.environ.get("CLAWGAUGE_TEST_SECRET")
        os.environ["CLAWGAUGE_TEST_SECRET"] = "not-for-verifier"
        try:
            self.assertEqual(self.grade()["status"], "passed")
        finally:
            if old is None:
                os.environ.pop("CLAWGAUGE_TEST_SECRET", None)
            else:
                os.environ["CLAWGAUGE_TEST_SECRET"] = old

    def test_generic_argv_candidate_placeholder_and_bounded_output(self):
        self.components = [{"id": "cmd", "role": "score", "kind": "command", "weight": 1,
                            "argv": [sys.executable, "-c",
                                     "import os,sys; assert os.getcwd()==sys.argv[2]; assert sys.argv[1]!=sys.argv[2]; print('x'*20000)",
                                     "{candidate_root}", "{grader_root}"]}]
        result = self.grade()
        self.assertEqual(result["status"], "passed")
        self.assertLessEqual(len(result["components"][0]["output"].encode()), module.MAX_OUTPUT_BYTES)

    def test_path_confinement_including_symlinks(self):
        outside = self.root / "outside.py"
        outside.write_text("raise SystemExit(0)")
        (self.candidate / "escape").symlink_to(outside)
        self.components = [{"id": "file", "role": "gate", "kind": "file_exists", "path": "../outside.py"}]
        self.assertEqual(self.grade()["status"], "verifier_error")
        self.components[0]["path"] = "escape"
        self.assertEqual(self.grade()["status"], "verifier_error")
        self.components = [{"id": "py", "role": "gate", "kind": "python", "path": "../outside.py"}]
        self.assertEqual(self.grade()["status"], "verifier_error")
        self.components = [{"id": "cmd", "role": "gate", "kind": "command", "argv": [sys.executable], "cwd": ".."}]
        self.assertEqual(self.grade()["status"], "verifier_error")

    def test_determinism_and_manifest_validation(self):
        (self.candidate / "ok").touch()
        self.components = [{"id": "ok", "role": "score", "kind": "file_exists", "path": "ok", "weight": 1}]
        self.assertEqual(self.grade(), self.grade())
        del self.threshold
        self.threshold = None
        with self.assertRaisesRegex(ValueError, "passing_threshold"):
            self.grade()
        self.threshold = 0.5
        self.components[0]["role"] = "gate"
        with self.assertRaisesRegex(ValueError, "only score"):
            self.grade()


if __name__ == "__main__":
    unittest.main()
