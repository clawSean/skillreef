"""Historical v1 public entry points never execute candidates or models by default."""
from __future__ import annotations

import json
import hashlib
import hmac
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

RUNTIME_SCRIPTS = Path(__file__).resolve().parents[1] / "resources/clawosseum-runtime/scripts"


def _legacy_grader():
    spec = importlib.util.spec_from_file_location("legacy_directional_grader", RUNTIME_SCRIPTS / "grade_directional_case.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _caller_minted_receipt(task_id: str, workspace: Path, manifest: Path, key: bytes) -> dict[str, str]:
    payload = {"schema": "clawgauge.v1-synthetic-fixture-receipt.v1",
               "task_id": task_id, "workspace": str(workspace.resolve()),
               "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}
    return {**payload, "mac": hmac.new(key, json.dumps(payload, sort_keys=True,
                                           separators=(",", ":")).encode(), hashlib.sha256).hexdigest()}


class LegacyPathQuarantineTests(unittest.TestCase):
    def test_direct_python_api_rejects_caller_minted_receipts_and_drift(self):
        grader = _legacy_grader()
        key = b"caller-controls-this-entire-32-byte-key"
        task = "t1-bugfix-discount"
        arbitrary_workspace = Path(__file__).resolve().parents[2]
        manifest = grader.DEFAULT_MANIFEST
        receipt = _caller_minted_receipt(task, arbitrary_workspace, manifest, key)
        with tempfile.TemporaryDirectory(prefix="clawgauge-v1-drift-") as temp:
            changed_manifest = Path(temp) / "directional-9.json"
            changed_manifest.write_bytes(manifest.read_bytes() + b"\n")
            variants = (
                ("self-signed", task, arbitrary_workspace, manifest, receipt, key),
                ("workspace-drift", task, Path(temp), manifest, receipt, key),
                ("task-drift", "t2-test-repair", arbitrary_workspace, manifest, receipt, key),
                ("source-drift", task, arbitrary_workspace, changed_manifest, receipt, key),
                ("resigned-source-drift", task, arbitrary_workspace, changed_manifest,
                 _caller_minted_receipt(task, arbitrary_workspace, changed_manifest, key), key),
                ("no-receipt", task, arbitrary_workspace, manifest, None, None),
            )
            with patch.object(grader, "grade_component", side_effect=AssertionError("component dispatched")) as component, \
                    patch.object(grader, "load_task", side_effect=AssertionError("manifest read")) as load, \
                    patch("subprocess.run", side_effect=AssertionError("candidate/model launch")) as launch:
                for label, task_id, workspace, source, signed, signing_key in variants:
                    with self.subTest(label=label):
                        result = grader.grade(task_id, workspace, manifest_path=source,
                                              trusted_synthetic_receipt=signed, synthetic_key=signing_key)
                        self.assertEqual((result["status"], result["score"], result["components"],
                                          result["candidate_launches"], result["model_calls"]),
                                         ("not_qualified", None, [], 0, 0))
                        self.assertFalse(result["rank_admissible"])
                self.assertEqual((component.call_count, load.call_count, launch.call_count), (0, 0, 0))

    def test_direct_component_and_process_entrypoints_cannot_launch(self):
        grader = _legacy_grader()
        with patch("subprocess.run", side_effect=AssertionError("candidate/model launch")) as launch:
            for kind in ("python", "pytest", "file_exists", "trajectory"):
                with self.subTest(kind=kind), self.assertRaisesRegex(RuntimeError, "quarantined"):
                    grader.grade_component({"kind": kind, "path": "candidate.py", "weight": 1.0},
                                           workspace=Path.cwd(), grader_root=RUNTIME_SCRIPTS,
                                           trajectory={})
            with self.assertRaisesRegex(RuntimeError, "quarantined"):
                grader.run_process([sys.executable, "candidate.py"], cwd=Path.cwd(), env={})
            self.assertEqual(launch.call_count, 0)

    def test_v1_grader_cli_nq_without_reading_candidate_workspace(self):
        result = subprocess.run([sys.executable, str(RUNTIME_SCRIPTS / "grade_directional_case.py"),
                                 "--task", "t1-bugfix-discount", "--workspace", "/nonexistent/candidate"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        row = json.loads(result.stdout)
        self.assertEqual((row["status"], row["score"], row["components"],
                          row["candidate_launches"]), ("not_qualified", None, [], 0))
        self.assertFalse(row["rank_admissible"])

    def test_v1_chat_campaign_cli_nq_without_model_or_network(self):
        result = subprocess.run([sys.executable, str(RUNTIME_SCRIPTS / "run_chat_campaign.py")],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        row = json.loads(result.stdout)
        self.assertEqual((row["status"], row["score"], row["candidate_launches"],
                          row["model_calls"]), ("not_qualified", None, 0, 0))
        self.assertFalse(row["rank_admissible"])


if __name__ == "__main__":
    unittest.main()
