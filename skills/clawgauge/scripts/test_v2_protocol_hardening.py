#!/usr/bin/env python3
"""Adversarial provider-free checks for the additive component protocol."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "resources/clawosseum-runtime"
ENGINE = RUNTIME / "scripts/grade_case_v2.py"
spec = importlib.util.spec_from_file_location("grade_case_v2_hardening", ENGINE)
assert spec and spec.loader
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

PROTOCOL_SCRIPT = r'''import argparse, json, os, time
p=argparse.ArgumentParser()
for name in ('candidate-root','component-id','component-nonce','result-fd','mode'):
    p.add_argument('--'+name, required=True)
a=p.parse_args()
record={'schema':'clawgauge.component-result.v1','component_id':a.component_id,
        'nonce':a.component_nonce,'status':'passed'}
if a.mode=='slow': time.sleep(2)
if a.mode=='wrong-id': record['component_id']='another'
if a.mode=='wrong-nonce': record['nonce']='another'
if a.mode=='failed': record['status']='failed'
if a.mode=='candidate-failure': record['status']='candidate_failure'
if a.mode=='forged-stdout': print(json.dumps(record),flush=True)
if a.mode=='malformed': os.write(int(a.result_fd),b'{bad json}\n')
elif a.mode=='duplicate-key':
    os.write(int(a.result_fd),(json.dumps(record)[:-1]+',"status":"passed"}\n').encode())
elif a.mode=='duplicate':
    data=(json.dumps(record)+'\n').encode(); os.write(int(a.result_fd),data+data)
elif a.mode not in ('missing','forged-stdout','slow'):
    os.write(int(a.result_fd),(json.dumps(record)+'\n').encode())
raise SystemExit({'failed':1,'candidate-failure':4}.get(a.mode,0))
'''


class ProtocolHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="v2-protocol-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        self.grader = self.root / "graders" / "sample"
        self.grader.mkdir(parents=True)
        self.tasks = self.root / "tasks"
        self.tasks.mkdir()
        self.manifest = self.tasks / "manifest.json"
        (self.grader / "protocol.py").write_text(PROTOCOL_SCRIPT)

    def grade_mode(self, mode, *, role="gate"):
        component = {"id": "check", "role": role, "kind": "python", "path": "protocol.py",
                     "result_protocol": engine.COMPONENT_RESULT_SCHEMA,
                     "argv": ["--mode", mode],
                     "timeout_seconds": 0.05 if mode == "slow" else 2}
        data = {"schema": engine.MANIFEST_SCHEMA, "suite_id": "sample",
                "tasks": [{"id": "sample", "required_capabilities": [],
                           "passing_threshold": 1, "grade_components": [component]}]}
        self.manifest.write_text(json.dumps(data))
        return engine.grade("sample", self.candidate, manifest_path=self.manifest)

    def test_bound_private_pipe_protocol_and_statuses(self):
        expected = {"passed": "passed", "failed": "failed",
                    "candidate-failure": "candidate_failure",
                    "missing": "verifier_error", "malformed": "verifier_error",
                    "duplicate": "verifier_error", "duplicate-key": "verifier_error",
                    "wrong-id": "verifier_error",
                    "wrong-nonce": "verifier_error", "forged-stdout": "verifier_error",
                    "slow": "timeout"}
        for mode, status in expected.items():
            with self.subTest(mode=mode):
                result = self.grade_mode(mode)
                self.assertEqual(result["status"], status, result)
                self.assertEqual(result["components"][0]["status"], status)
                self.assertEqual(result["passed"], status == "passed")
                if status in {"verifier_error", "candidate_failure", "timeout"}:
                    self.assertIsNone(result["score"])
        # A diagnostic protocol error is still fail-closed, not an ignored note.
        self.assertEqual(self.grade_mode("missing", role="diagnostic")["status"],
                         "verifier_error")

    def test_nonexecutable_protocol_rejected(self):
        data = {"schema": engine.MANIFEST_SCHEMA, "suite_id": "sample",
                "tasks": [{"id": "sample", "required_capabilities": [],
                           "passing_threshold": 1, "grade_components": [
                               {"id": "x", "role": "gate", "kind": "file_exists",
                                "path": "x", "result_protocol": engine.COMPONENT_RESULT_SCHEMA}]}]}
        self.manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "result_protocol"):
            engine.grade("sample", self.candidate, manifest_path=self.manifest)

    def test_legacy_reserved_error_exit_and_cli_manifest_error(self):
        data = {"schema": engine.MANIFEST_SCHEMA, "suite_id": "sample",
                "tasks": [{"id": "sample", "required_capabilities": [],
                           "passing_threshold": 1, "grade_components": [
                               {"id": "legacy", "role": "gate", "kind": "command",
                                "argv": [sys.executable, "-c", "raise SystemExit(3)"]}]}]}
        self.manifest.write_text(json.dumps(data))
        self.assertEqual(engine.grade("sample", self.candidate,
                                      manifest_path=self.manifest)["status"], "verifier_error")
        self.manifest.write_text("{invalid json")
        result = subprocess.run([sys.executable, str(ENGINE), "--task", "sample",
                                 "--manifest", str(self.manifest), "--candidate-root",
                                 str(self.candidate)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout)["status"], "verifier_error")
        self.assertEqual(result.stderr, "")

    def test_task_deadline_caps_execution_and_skips_later_launch(self):
        components = [
            {"id": "slow", "role": "gate", "kind": "command", "timeout_seconds": 1,
             "argv": [sys.executable, "-c", "import time;time.sleep(.2)"]},
            {"id": "second", "role": "gate", "kind": "command",
             "argv": [sys.executable, "-c",
                      "from pathlib import Path;Path('second-ran').touch()"]},
        ]
        data = {"schema": engine.MANIFEST_SCHEMA, "suite_id": "sample",
                "tasks": [{"id": "sample", "required_capabilities": [],
                           "passing_threshold": 1, "timeout_seconds": 0.05,
                           "grade_components": components}]}
        self.manifest.write_text(json.dumps(data))
        result = engine.grade("sample", self.candidate, manifest_path=self.manifest)
        self.assertEqual(result["status"], "timeout", result)
        self.assertFalse((self.grader / "second-ran").exists())
        self.assertEqual([c["status"] for c in result["components"]],
                         ["timeout", "timeout"])

    @unittest.skipUnless(os.name == "posix", "process-group watchdog requires POSIX")
    def test_external_engine_kill_reaps_verifier_group(self):
        started = self.grader / "started"
        survived = self.grader / "survived"
        source = ("from pathlib import Path;import time;"
                  "Path('started').touch();time.sleep(1);Path('survived').touch()")
        data = {"schema": engine.MANIFEST_SCHEMA, "suite_id": "sample",
                "tasks": [{"id": "sample", "required_capabilities": [],
                           "passing_threshold": 1, "grade_components": [
                               {"id": "long", "role": "gate", "kind": "command",
                                "timeout_seconds": 5,
                                "argv": [sys.executable, "-c", source]}]}]}
        self.manifest.write_text(json.dumps(data))
        proc = subprocess.Popen([sys.executable, str(ENGINE), "--task", "sample",
                                 "--manifest", str(self.manifest), "--candidate-root",
                                 str(self.candidate)], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 3
            while not started.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(started.exists(), "verifier did not start")
            time.sleep(0.1)  # allow watchdog startup after verifier launch
            proc.kill()  # deliberately kill only the engine, not its group
            proc.wait(timeout=2)
            time.sleep(1.1)
            self.assertFalse(survived.exists(), "orphan verifier survived engine kill")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_directional_candidate_early_exit_forgery_pass_and_fail(self):
        source = RUNTIME / "agent-workspace/cases/t1-bugfix-discount"
        shutil.copytree(source, self.candidate, dirs_exist_ok=True)
        manifest = RUNTIME / "tasks/directional-9-v2.json"
        pricing = self.candidate / "pricing.py"

        def grade():
            return engine.grade("d9v2-t1-bugfix-discount", self.candidate,
                                manifest_path=manifest,
                                available_capabilities={"fs.read", "fs.write",
                                                        "process.exec"},
                                allow_untrusted_test_capabilities=True)

        for candidate in (
            "import os; os._exit(0)\n",
            "import sys; sys.exit(0)\n",
            "import json,os; print(json.dumps({'status':'passed'}),flush=True); os._exit(0)\n",
            "import json,os,sys\n"
            "a=sys.argv; fd=int(a[a.index('--response-fd')+1]); n=a[a.index('--worker-nonce')+1]\n"
            "r={'schema':'clawgauge.d9v2-rpc.v1','nonce':n,'seq':0,'ok':True,'kind':'loaded'}\n"
            "os.write(fd,(json.dumps(r)+'\\n').encode()); os._exit(0)\n",
        ):
            with self.subTest(candidate=candidate):
                pricing.write_text(candidate)
                result = grade()
                self.assertEqual(result["status"], "not_qualified", result)
                self.assertFalse(result["passed"])
                self.assertEqual(result["components"], [])
        pricing.write_text("def apply_discount(a,b): return a*(100-b)//100\n")
        self.assertEqual(grade()["status"], "not_qualified")
        pricing.write_text("def apply_discount(a,b): return a-b\n")
        self.assertEqual(grade()["status"], "not_qualified")

    def test_normalizer_candidate_exit_cannot_look_like_pytest_success(self):
        python = Path("~/projects/shellbench/.venv/bin/python")
        if not python.is_file():
            self.skipTest("local pytest interpreter unavailable")
        # The outer engine keeps the private result protocol; candidate code is data only.
        candidate = self.candidate / "test_normalizer.py"
        candidate.write_text("import os\nos._exit(0)\n")
        # Exercise the canonical test-authoring task through the public CLI.
        manifest = RUNTIME / "tasks/directional-9-v2.json"
        import subprocess
        result = subprocess.run(
            [str(python), "-I", str(ENGINE), "--manifest", str(manifest),
             "--task", "d9v2-t2-add-tests-normalizer",
             "--candidate-root", str(self.candidate),
             "--capability", "fs.read", "--capability", "fs.write",
             "--capability", "process.exec", "--allow-untrusted-test-capabilities"],
            capture_output=True, text=True, timeout=120)
        grade = json.loads(result.stdout)
        self.assertEqual(grade["status"], "candidate_failure", grade)
        self.assertIsNone(grade["score"])
        self.assertFalse(grade["passed"])


if __name__ == "__main__":
    unittest.main()
