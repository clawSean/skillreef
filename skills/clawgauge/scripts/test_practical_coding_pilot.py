"""Provider-free tests for the practical coding pilot controller."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


SCRIPT = Path(__file__).with_name("run_practical_coding_pilot.py")
SPEC = importlib.util.spec_from_file_location("clawgauge_practical", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("unable to load practical pilot module")
PILOT = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PILOT
SPEC.loader.exec_module(PILOT)


class MockHandler(BaseHTTPRequestHandler):
    calls: list[dict] = []
    fail_first_post = False
    delay_post_seconds = 0

    def log_message(self, *_args):
        return

    def _json(self, status: int, value: dict) -> None:
        raw = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Request-Id", f"request-{len(self.calls)}")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except BrokenPipeError:
            pass

    def do_GET(self):
        model = self.path.rsplit("/", 1)[-1]
        self.calls.append({"method": "GET", "model": model, "authorization": self.headers.get("Authorization")})
        self._json(200, {"id": model, "object": "model"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        self.calls.append(
            {
                "method": "POST",
                "model": payload.get("model"),
                "max_output_tokens": payload.get("max_output_tokens"),
                "store": payload.get("store"),
                "reasoning_effort": (payload.get("reasoning") or {}).get("effort"),
                "format_type": ((payload.get("text") or {}).get("format") or {}).get("type"),
                "authorization": self.headers.get("Authorization"),
            }
        )
        if self.delay_post_seconds:
            time.sleep(self.delay_post_seconds)
        if self.fail_first_post:
            self.fail_first_post = False
            self._json(500, {"error": "synthetic failure"})
            return
        text = json.dumps({"files": [{"path": "src/pkg/fix.py", "content": "VALUE = 1\n"}], "summary": "fixed"})
        self._json(
            200,
            {
                "id": f"response-{len(self.calls)}",
                "model": payload["model"],
                "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "total_tokens": 120,
                    "input_tokens_details": {"cached_tokens": 10},
                },
            },
        )


class PracticalPilotTests(unittest.TestCase):
    def setUp(self):
        MockHandler.calls = []
        MockHandler.fail_first_post = False
        MockHandler.delay_post_seconds = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.task_manifest = self.root / "task-manifest.json"
        self.task_manifest.write_text('{"schema":"test"}\n', encoding="utf-8")
        self.verifier = self.root / "verify.py"
        self.verifier.write_text(
            "import argparse, os\n"
            "p=argparse.ArgumentParser(); p.add_argument('--candidate-root'); p.parse_args()\n"
            "assert 'MOCK_A_KEY' not in os.environ and 'MOCK_B_KEY' not in os.environ\n"
            "print('PASS synthetic grader')\n",
            encoding="utf-8",
        )
        self.case_root = self.root / "case"
        seed = self.case_root / "src/pkg/fix.py"
        seed.parent.mkdir(parents=True)
        seed.write_text("VALUE=0\n", encoding="utf-8")
        self.task_data = {
            "id": "cd-test-python",
            "timeout_seconds": 30,
            "grader_tree_sha256": "0" * 64,
            "case_files": ["src/pkg/fix.py"],
            "source_case_hashes": {"src/pkg/fix.py": PILOT.sha256_file(seed)},
            "candidate_output_contract": {
                "allowed_globs": ["src/pkg/*.py"],
                "required_artifact_groups": [["src/pkg/fix.py"]],
                "max_changed_files": 2,
                "max_file_bytes": 1024,
                "max_total_changed_bytes": 2048,
            },
        }
        self.prepared = PILOT.PreparedTask(
            task=self.task_data,
            prompt="synthetic public task",
            prompt_sha256=PILOT.sha256_bytes(b"synthetic public task"),
            estimated_input_tokens=4,
            input_upper_tokens=1000,
            case_root=self.case_root,
            grader_root=self.root,
            verifier=self.verifier,
            grader_timeout_seconds=5,
        )
        os.environ["MOCK_A_KEY"] = "test-a"
        os.environ["MOCK_B_KEY"] = "test-b"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()
        os.environ.pop("MOCK_A_KEY", None)
        os.environ.pop("MOCK_B_KEY", None)

    def manifest(self) -> dict:
        route = {
            "provider": "mock",
            "base_url": self.base_url,
            "max_output_tokens": 256,
            "input_usd_per_million": PILOT.Decimal("1"),
            "cached_input_usd_per_million": PILOT.Decimal("0.5"),
            "output_usd_per_million": PILOT.Decimal("2"),
        }
        return {
            "schema": PILOT.SCHEMA,
            "campaign_id": "mock-pilot",
            "claim_boundary": "provider-free test",
            "task_manifest": str(self.task_manifest),
            "source_root": "unused",
            "runtime_root": "unused",
            "python_executable": str(Path(os.sys.executable).resolve()),
            "tasks": ["cd-test-python"],
            "routes": [
                {**route, "id": "mock-a", "model": "mock-a-model", "api_key_env": "MOCK_A_KEY"},
                {**route, "id": "mock-b", "model": "mock-b-model", "api_key_env": "MOCK_B_KEY"},
            ],
            "repetitions": 1,
            "automatic_retries": 0,
            "bounds": {
                "aggregate_token_cap": 5000,
                "aggregate_cost_usd_cap": PILOT.Decimal("1"),
                "input_overhead_tokens": 0,
                "max_prompt_bytes": 10000,
                "response_body_max_bytes": 100000,
                "preflight_timeout_seconds": 2,
                "cell_timeout_seconds": 5,
                "campaign_timeout_seconds": 30,
                "grader_grace_seconds": 2,
            },
        }

    def test_full_mock_campaign_is_capped_graded_and_secret_free(self):
        manifest = self.manifest()
        plan = PILOT.build_plan(manifest, [self.prepared])
        run_dir = self.root / "run"
        outcome = PILOT.execute_campaign(manifest, [self.prepared], plan, run_dir)
        self.assertEqual(outcome["status"], "complete")
        self.assertEqual(outcome["completed_calls"], 2)
        self.assertEqual(outcome["observed_total_tokens"], 240)
        self.assertEqual([row["score"] for row in outcome["cells"]], [1.0, 1.0])
        self.assertIn("Rank admissible: **no**", (run_dir / "SUMMARY.md").read_text(encoding="utf-8"))
        posts = [row for row in MockHandler.calls if row["method"] == "POST"]
        self.assertEqual(len(posts), 2)
        self.assertEqual({row["max_output_tokens"] for row in posts}, {256})
        self.assertEqual({row["store"] for row in posts}, {False})
        self.assertEqual({row["reasoning_effort"] for row in posts}, {"low"})
        self.assertEqual({row["format_type"] for row in posts}, {"json_schema"})
        all_bytes = b"".join(path.read_bytes() for path in run_dir.rglob("*") if path.is_file())
        self.assertNotIn(b"test-a", all_bytes)
        self.assertNotIn(b"test-b", all_bytes)

    def test_http_failure_stops_without_retry(self):
        manifest = self.manifest()
        plan = PILOT.build_plan(manifest, [self.prepared])
        MockHandler.fail_first_post = True
        outcome = PILOT.execute_campaign(manifest, [self.prepared], plan, self.root / "failed-run")
        self.assertEqual(outcome["status"], "safe_stop_unknown_spend")
        posts = [row for row in MockHandler.calls if row["method"] == "POST"]
        self.assertEqual(len(posts), 1)

    def test_provider_call_runs_in_killable_deadline_worker(self):
        manifest = self.manifest()
        manifest["routes"] = manifest["routes"][:1]
        manifest["bounds"]["cell_timeout_seconds"] = 1
        plan = PILOT.build_plan(manifest, [self.prepared])
        MockHandler.delay_post_seconds = 3
        started = time.monotonic()
        outcome = PILOT.execute_campaign(manifest, [self.prepared], plan, self.root / "timeout-run")
        self.assertEqual(outcome["status"], "safe_stop_unknown_spend")
        self.assertLess(time.monotonic() - started, 2.5)
        posts = [row for row in MockHandler.calls if row["method"] == "POST"]
        self.assertEqual(len(posts), 1)

    def test_plan_rejects_aggregate_token_overcommit(self):
        manifest = self.manifest()
        manifest["bounds"]["aggregate_token_cap"] = 2000
        with self.assertRaisesRegex(PILOT.PilotError, "full matched plan needs"):
            PILOT.build_plan(manifest, [self.prepared])

    def test_candidate_parser_and_contract_reject_traversal(self):
        files, summary = PILOT.parse_candidate(
            json.dumps({"files": [{"path": "src/pkg/fix.py", "content": "VALUE=1\n"}], "summary": "ok"})
        )
        PILOT.validate_export_contract(self.task_data, files)
        self.assertEqual(summary, "ok")
        legacy, _ = PILOT.parse_candidate(
            json.dumps({"files": {"src/pkg/fix.py": "VALUE=1\n"}, "summary": "legacy"})
        )
        self.assertEqual(legacy, files)
        with self.assertRaises(PILOT.PilotError):
            PILOT.parse_candidate(json.dumps({"files": {"../escape.py": "x"}, "summary": "bad"}))
        with self.assertRaises(PILOT.PilotError):
            PILOT.parse_candidate(json.dumps({"files": [
                {"path": "src/pkg/fix.py", "content": "x"},
                {"path": "src/pkg/fix.py", "content": "y"}
            ], "summary": "duplicate"}))

    def test_usage_must_be_closed_and_consistent(self):
        with self.assertRaises(PILOT.CallStateUnknown):
            PILOT.normalize_usage({"usage": {"input_tokens": 2, "output_tokens": 3, "total_tokens": 4}})

    def test_hard_wall_timeout_interrupts_blocking_work(self):
        with self.assertRaises(TimeoutError):
            with PILOT.HardWallTimeout(1):
                time.sleep(2)

    def test_manifest_rejects_claude_and_nonzero_retries(self):
        raw = {
            "schema": PILOT.SCHEMA,
            "campaign_id": "bad-pilot",
            "claim_boundary": "test",
            "task_manifest": "unused",
            "source_root": "unused",
            "runtime_root": "unused",
            "python_executable": str(Path(os.sys.executable).resolve()),
            "tasks": ["cd-test-python"],
            "routes": [
                {
                    "id": "mock-a", "provider": "mock", "base_url": self.base_url,
                    "model": "claude-test", "api_key_env": "MOCK_A_KEY", "max_output_tokens": 256,
                    "input_usd_per_million": "1", "cached_input_usd_per_million": "1",
                    "output_usd_per_million": "1"
                },
                {
                    "id": "mock-b", "provider": "mock", "base_url": self.base_url,
                    "model": "other", "api_key_env": "MOCK_B_KEY", "max_output_tokens": 256,
                    "input_usd_per_million": "1", "cached_input_usd_per_million": "1",
                    "output_usd_per_million": "1"
                }
            ],
            "repetitions": 1,
            "automatic_retries": 1,
            "bounds": {
                "aggregate_token_cap": 5000, "aggregate_cost_usd_cap": "1",
                "input_overhead_tokens": 0, "max_prompt_bytes": 10000,
                "response_body_max_bytes": 100000, "preflight_timeout_seconds": 2,
                "cell_timeout_seconds": 5, "campaign_timeout_seconds": 30,
                "grader_grace_seconds": 2
            }
        }
        path = self.root / "bad.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(PILOT.PilotError):
            PILOT.load_manifest(path, allow_loopback=True)


if __name__ == "__main__":
    unittest.main()
