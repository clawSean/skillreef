"""Provider-free tests for the ChatGPT OAuth coding pilot adapter."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_oauth_coding_pilot.py"
SPEC = importlib.util.spec_from_file_location("oauth_pilot", SCRIPT)
assert SPEC and SPEC.loader
PILOT = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PILOT
SPEC.loader.exec_module(PILOT)


class OAuthPilotTests(unittest.TestCase):
    def setUp(self):
        self.manifest = ROOT / "templates" / "practical-coding-sol6-oauth.json"
        self.reference = (
            ROOT / "runs" / "20260930T2011-practical-coding-xai" /
            "posthoc-grade-v2" / "export" / "src" / "exception_wire" / "serializer.py"
        )

    def receipt(self, run_dir: Path, *, auth_mode: str = "chatgpt_oauth", output_tokens: int = 100):
        plan = json.loads((run_dir / "PLAN.json").read_text())
        cell = plan["cells"][0]
        content = self.reference.read_text(encoding="utf-8")
        return {
            "schema": PILOT.RECEIPT_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "cell_id": cell["cell_id"],
            "task_id": cell["task_id"],
            "route_id": plan["route"]["id"],
            "provider": "openai",
            "model": "openai/gpt-6-sol",
            "agent_id": "clawgauge",
            "agent_runtime": "codex",
            "auth_mode": auth_mode,
            "fallback_used": False,
            "session_key": "agent:clawgauge:subagent:test",
            "tool_calls": 0,
            "transport_status": "ok",
            "transport_note": None,
            "elapsed_seconds": 2.5,
            "usage": {
                "input_tokens": 1000,
                "output_tokens": output_tokens,
                "total_tokens": 1000 + output_tokens,
            },
            "candidate": {
                "files": [{"path": "src/exception_wire/serializer.py", "content": content}],
                "summary": "repair exception graph serialization",
            },
        }

    def test_prepare_pins_oauth_route_and_budget(self):
        with tempfile.TemporaryDirectory() as temporary:
            run_dir = Path(temporary) / "run"
            result = PILOT.prepare(self.manifest, run_dir)
            plan = json.loads((run_dir / "PLAN.json").read_text())
            self.assertEqual(result["cells"], 3)
            self.assertEqual(plan["route"]["model"], "openai/gpt-6-sol")
            self.assertEqual(plan["route"]["auth_mode"], "chatgpt_oauth")
            self.assertLessEqual(plan["worst_case_token_reserve"], plan["bounds"]["aggregate_token_cap"])
            for cell in plan["cells"]:
                prompt = run_dir / cell["prompt_path"]
                self.assertTrue(prompt.is_file())
                self.assertEqual(PILOT.BASE.sha256_file(prompt), cell["prompt_sha256"])

    def test_ingest_grades_detached_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            run_dir = Path(temporary) / "run"
            PILOT.prepare(self.manifest, run_dir)
            receipt_path = Path(temporary) / "receipt.json"
            receipt_path.write_text(json.dumps(self.receipt(run_dir)), encoding="utf-8")
            result = PILOT.ingest(run_dir, receipt_path)
            self.assertTrue(result["qualified"])
            self.assertEqual(result["grade"]["status"], "pass")
            self.assertEqual(result["campaign_status"], "running")

    def test_ingest_rejects_non_oauth_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            run_dir = Path(temporary) / "run"
            PILOT.prepare(self.manifest, run_dir)
            receipt_path = Path(temporary) / "receipt.json"
            receipt_path.write_text(json.dumps(self.receipt(run_dir, auth_mode="api_key")), encoding="utf-8")
            with self.assertRaises(PILOT.BASE.PilotError):
                PILOT.ingest(run_dir, receipt_path)
            state = json.loads((run_dir / "STATE.json").read_text())
            self.assertEqual(state["next_index"], 0)

    def test_output_overage_fails_closed_after_grading(self):
        with tempfile.TemporaryDirectory() as temporary:
            run_dir = Path(temporary) / "run"
            PILOT.prepare(self.manifest, run_dir)
            receipt_path = Path(temporary) / "receipt.json"
            receipt_path.write_text(json.dumps(self.receipt(run_dir, output_tokens=7000)), encoding="utf-8")
            result = PILOT.ingest(run_dir, receipt_path)
            self.assertFalse(result["qualified"])
            self.assertEqual(result["grade"]["status"], "pass")
            self.assertEqual(result["campaign_status"], "blocked")
            self.assertIn("per_call_output_token_cap", result["violations"])

    def test_legacy_direct_manifest_cannot_touch_real_provider(self):
        command = [
            sys.executable,
            str(ROOT / "scripts" / "run_practical_coding_pilot.py"),
            "--manifest", str(ROOT / "templates" / "practical-coding-pilot.json"),
            "--preflight-only",
        ]
        completed = subprocess.run(command, text=True, capture_output=True, timeout=30, check=False)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("metered provider profiles are disabled", completed.stderr)


if __name__ == "__main__":
    unittest.main()
