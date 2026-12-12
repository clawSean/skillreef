#!/usr/bin/env python3
"""Adversarial, provider-free tests for the v2 controller foundation."""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import v2_controller as c


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "resources/clawosseum-runtime"
KEY = b"synthetic-test-key-never-for-production-0123456789"
OBS_KEY = b"synthetic-observer-key-never-for-production-0123456789"


def routes() -> list[dict]:
    return [{
        "id": f"r{i}", "provider": "synthetic", "model": f"synthetic/m{i}",
        "runtime": "synthetic", "runtime_version": "0-test", "adapter": "synthetic",
        "adapter_version": "0-test", "reasoning": "none", "fast": False,
        "fallback": False, "sandbox": "synthetic", "auth_account": "none",
    } for i in range(4)]


def plan() -> dict:
    return c.make_plan("synthetic", routes(), RUNTIME)


def synthetic_verify(ledger, row, campaign, key, artifact_root=None):
    return c.verify_receipt(row, campaign, key, artifact_root, ledger=ledger,
                            synthetic_test_only=artifact_root is None)


def synthetic_aggregate(ledger, campaign, rows, key):
    return c.aggregate(campaign, rows, key, ledger=ledger, synthetic_test_only=True)


def receipt(p: dict, cell: dict, nonce: str, status: str, *, score=None,
            missing=None, cleanup_complete=True, suffix="") -> dict:
    if isinstance(nonce, c.CellLedger):
        nonce = nonce.issue(cell["cell_id"], plan=p)
    pins = next(r for r in p["routes"] if r["id"] == cell["route_id"])
    attempted = status != "not_qualified"
    payload = {
        "schema": c.RECEIPT_SCHEMA, "plan_sha256": c.plan_hash(p),
        "asset_contract_sha256": c.digest(p["asset_contract"]),
        "cell_id": cell["cell_id"], "sequence": cell["sequence"],
        "task_id": cell["task_id"], "trial": cell["trial"],
        "route_id": cell["route_id"], "route_pins": pins, "nonce": nonce,
        "status": status, "score": score, "missing_capabilities": missing or [],
        "nq_reasons": [] if status != "not_qualified" or missing else ["trusted_route_tool_canary_unavailable"],
        "model_calls": 1 if attempted else 0, "retry_count": 0,
        "components": [{"id": "synthetic-check", "status": status}] if status in c.QUALITY_STATUSES else [],
        "session_id": "session-" + cell["cell_id"] + suffix if attempted else None,
        "workspace_id": "workspace-" + cell["cell_id"] + suffix if attempted else None,
        "seed_sha256": "c" * 64 if status in c.QUALITY_STATUSES else None,
        "candidate_snapshot_sha256": "d" * 64 if status in c.QUALITY_STATUSES else None,
        "candidate_export_sha256": "a" * 64 if status in c.QUALITY_STATUSES else None,
        "verifier": {"id": "verifier-" + cell["cell_id"] + suffix, "fresh": True,
                     "export_sha256": "a" * 64, "receipt_sha256": "a" * 64}
                    if status in c.QUALITY_STATUSES else None,
        "cleanup": {"complete": cleanup_complete,
                    "descendants_remaining": 0 if cleanup_complete else 1,
                    "receipt_sha256": "b" * 64},
        "timing": {"cell_budget_seconds": 720, "cleanup_grace_seconds": 10,
                   "elapsed_seconds": 1, "timed_out": status == "timeout"},
        "evidence": {},
    }
    if status in c.QUALITY_STATUSES:
        payload["evidence"] = {name: {"path": name + ".json", "sha256": "a" * 64}
                               for name in c.POSITIVE_ARTIFACTS}
        payload["evidence"]["cleanup_receipt"]["sha256"] = "b" * 64
    return c.seal_receipt(payload, KEY)


def nonce(index: int) -> str:
    return f"{index:048x}"


class ControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = plan()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = c.CellLedger(Path(self.temp.name) / "ledger")

    def tearDown(self):
        self.temp.cleanup()

    def cell(self, route="r0", task=None, trial=1):
        task = task or self.p["task_ids"][0]
        return next(x for x in self.p["cells"] if x["route_id"] == route and
                    x["task_id"] == task and x["trial"] == trial)

    def test_108_cell_deterministic_balanced_zero_retry_schedule(self):
        same = plan()
        self.assertEqual(c.plan_hash(self.p), c.plan_hash(same))
        self.assertEqual(len(self.p["cells"]), 108)
        self.assertTrue(self.p["serial_execution"])
        self.assertEqual(self.p["automatic_retries"], 0)
        self.assertTrue(all(x["max_attempts"] == 1 for x in self.p["cells"]))
        c.validate_plan(self.p)

    def test_missing_route_pin_and_fallback_fail_closed(self):
        for field in c.ROUTE_FIELDS:
            bad = routes()
            del bad[0][field]
            with self.subTest(field=field), self.assertRaises(c.GateError):
                c.make_plan("synthetic", bad, RUNTIME)
        bad = routes(); bad[0]["fallback"] = True
        with self.assertRaises(c.GateError):
            c.validate_routes(bad)

    def test_task_owned_output_allowlists_are_required_and_safe(self):
        source = json.loads((RUNTIME / "tasks/directional-9-v2.json").read_text())
        self.assertEqual(len(c.manifest_tasks(RUNTIME / "tasks/directional-9-v2.json")), 9)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "manifest.json"
            for outputs in (None, ["../escape"], ["answer.txt", "answer.txt"], [".git/config"]):
                altered = copy.deepcopy(source)
                if outputs is None:
                    del altered["tasks"][0]["candidate_output_paths"]
                else:
                    altered["tasks"][0]["candidate_output_paths"] = outputs
                path.write_text(json.dumps(altered))
                with self.subTest(outputs=outputs), self.assertRaises(c.GateError):
                    c.manifest_tasks(path)

    def test_durable_ledger_rejects_reused_cell(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = c.CellLedger(Path(temp) / "ledger")
            first = ledger.issue(self.cell()["cell_id"])
            self.assertEqual(len(first), 48)
            with self.assertRaises(c.GateError):
                ledger.issue(self.cell()["cell_id"])
            second = ledger.issue(self.cell(trial=2)["cell_id"])
            self.assertNotEqual(first, second)

    def test_policy_denial_and_missing_canary_pre_model_nq(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(json.dumps({"agents": {"entries": {"clawgauge": {
                "tools": {"allow": ["read", "write", "exec"],
                          "deny": ["browser", "sessions_*"]}}}}}))
            profile = c.policy_snapshot(path)
            browser = {"required_capabilities": ["browser.host_loopback"]}
            delegation = {"required_capabilities": ["delegate.spawn"]}
            basic = {"required_capabilities": ["fs.read"]}
            for task in (browser, delegation):
                result = c.preflight(task, profile)
                self.assertEqual(result["status"], "not_qualified")
                self.assertEqual(result["reason"], "agent_policy_denied")
            self.assertEqual(c.preflight(basic, profile)["reason"], "trusted_route_tool_canary_unavailable")
            dry = c.provider_free_dry_run(path, RUNTIME / "tasks/directional-9-v2.json")
            self.assertEqual(dry["stop_gate"], "capability_preflight")
            self.assertEqual(dry["aggregate"]["not_qualified_tasks"], 9)
            self.assertEqual((dry["model_calls"], dry["service_starts"], dry["verifier_starts"]), (0, 0, 0))
            self.assertTrue(dry["cleanup"]["complete"])

    def test_capability_observation_forged_stale_and_mismatched(self):
        profile = {"agent_tools": {"allow": ["read"], "deny": []}, "sha256": "c" * 64}
        cell = self.cell()
        payload = {
            "schema": c.CAPABILITY_SCHEMA, "cell_id": cell["cell_id"],
            "nonce": nonce(1), "task_id": cell["task_id"], "route_id": cell["route_id"],
            "plan_sha256": c.plan_hash(self.p), "agent_profile_sha256": profile["sha256"],
            "tool_catalog_sha256": "d" * 64, "route_receipt_sha256": "e" * 64,
            "seed_sha256": "f" * 64, "expires_at": int(time.time()) + 60,
            "canaries": [{"capability": "fs.read", "tool": "read", "outcome": "success",
                          "tool_receipt_sha256": "1" * 64}],
        }
        def sign(value):
            return {**value, "mac": hmac.new(OBS_KEY, c.canonical(value), hashlib.sha256).hexdigest()}
        good = sign(payload)
        c.verify_capability_observation(good, key=OBS_KEY, cell=cell, nonce=nonce(1),
                                        profile=profile, plan_sha256=c.plan_hash(self.p), required=["fs.read"])
        forged = copy.deepcopy(good); forged["canaries"][0]["outcome"] = "success-ish"
        with self.assertRaises(c.GateError):
            c.verify_capability_observation(forged, key=OBS_KEY, cell=cell, nonce=nonce(1),
                                            profile=profile, plan_sha256=c.plan_hash(self.p), required=["fs.read"])
        stale = sign({**payload, "expires_at": int(time.time()) - 1})
        with self.assertRaises(c.GateError):
            c.verify_capability_observation(stale, key=OBS_KEY, cell=cell, nonce=nonce(1),
                                            profile=profile, plan_sha256=c.plan_hash(self.p), required=["fs.read"])
        with self.assertRaises(c.GateError):
            c.verify_capability_observation(good, key=OBS_KEY, cell=self.cell(trial=2), nonce=nonce(1),
                                            profile=profile, plan_sha256=c.plan_hash(self.p), required=["fs.read"])
        with self.assertRaises(c.GateError):
            c.verify_capability_observation(good, key=OBS_KEY, cell=cell, nonce=nonce(2),
                                            profile=profile, plan_sha256=c.plan_hash(self.p), required=["fs.read"])

    def test_nq_reason_separate_from_capability_gap(self):
        cell = self.cell()
        row = receipt(self.p, cell, self.ledger, "not_qualified")
        self.assertEqual(row["missing_capabilities"], [])
        self.assertEqual(row["nq_reasons"], ["trusted_route_tool_canary_unavailable"])
        synthetic_verify(self.ledger, row, self.p, KEY)
        for reasons in ([], ["unknown_blocker"], ["trusted_route_tool_canary_unavailable"] * 2):
            bad = copy.deepcopy(row)
            bad["nq_reasons"] = reasons
            bad = c.seal_receipt({k: v for k, v in bad.items() if k != "mac"}, KEY)
            with self.subTest(reasons=reasons), self.assertRaises(c.GateError):
                synthetic_verify(self.ledger, bad, self.p, KEY)

    def test_receipt_forgery_staleness_and_pin_swap(self):
        item = receipt(self.p, self.cell(), self.ledger, "not_qualified", missing=["fs.read"])
        synthetic_verify(self.ledger, item, self.p, KEY)
        forged = copy.deepcopy(item); forged["status"] = "passed"
        with self.assertRaises(c.GateError):
            synthetic_verify(self.ledger, forged, self.p, KEY)
        stale = copy.deepcopy(item); stale["plan_sha256"] = "0" * 64
        stale = c.seal_receipt({k: v for k, v in stale.items() if k != "mac"}, KEY)
        with self.assertRaises(c.GateError):
            synthetic_verify(self.ledger, stale, self.p, KEY)
        mismatched = copy.deepcopy(item); mismatched["route_pins"]["model"] = "synthetic/other"
        mismatched = c.seal_receipt({k: v for k, v in mismatched.items() if k != "mac"}, KEY)
        with self.assertRaises(c.GateError):
            synthetic_verify(self.ledger, mismatched, self.p, KEY)

    def test_duplicate_cells_and_nonces_rejected(self):
        first = receipt(self.p, self.cell(), self.ledger, "not_qualified", missing=["fs.read"])
        second = receipt(self.p, self.cell(trial=2), self.ledger, "not_qualified", missing=["fs.read"])
        with self.assertRaisesRegex(c.GateError, "duplicate"):
            synthetic_aggregate(self.ledger, self.p, [first, first], KEY)
        second["nonce"] = first["nonce"]
        second = c.seal_receipt({k: v for k, v in second.items() if k != "mac"}, KEY)
        with self.assertRaisesRegex(c.GateError, "issued"):
            synthetic_aggregate(self.ledger, self.p, [first, second], KEY)

    def test_nq_error_timeout_denominators_and_pairwise_gap(self):
        task = self.p["task_ids"][0]
        rows = [
            receipt(self.p, self.cell("r0", task, 1), self.ledger, "passed", score=1.0),
            receipt(self.p, self.cell("r0", task, 2), self.ledger, "failed", score=0.0),
            receipt(self.p, self.cell("r0", task, 3), self.ledger, "verifier_error"),
            receipt(self.p, self.cell("r1", task, 1), self.ledger, "not_qualified", missing=["fs.read"]),
            receipt(self.p, self.cell("r1", task, 2), self.ledger, "timeout"),
        ]
        result = synthetic_aggregate(self.ledger, self.p, rows, KEY)
        self.assertEqual(result["route_coverage"]["r0"]["quality_mean"], 0.5)
        self.assertEqual(result["route_coverage"]["r0"]["qualified_cells"], 2)
        self.assertIsNone(result["route_coverage"]["r1"]["quality_mean"])
        self.assertEqual(result["route_coverage"]["r1"]["capability_gaps"], {"fs.read": 1})
        self.assertFalse(result["rank_admissible"])
        pair = next(x for x in result["pairwise_qualified_intersections"] if x["routes"] == ["r0", "r1"])
        self.assertEqual(pair["paired_qualified_cells"], 0)

    def test_cleanup_failure_cannot_score(self):
        bad = receipt(self.p, self.cell(), self.ledger, "passed", score=1.0, cleanup_complete=False)
        with self.assertRaises(c.GateError):
            synthetic_verify(self.ledger, bad, self.p, KEY)
        infrastructure = receipt(self.p, self.cell(), bad["nonce"], "infrastructure_error", cleanup_complete=False)
        synthetic_verify(self.ledger, infrastructure, self.p, KEY)
        result = synthetic_aggregate(self.ledger, self.p, [infrastructure], KEY)
        self.assertIsNone(result["route_coverage"]["r0"]["quality_mean"])

    def test_positive_production_receipt_stops_at_missing_trusted_producer(self):
        row = receipt(self.p, self.cell(), self.ledger, "passed", score=1.0)
        with tempfile.TemporaryDirectory() as temp:
            for name in c.POSITIVE_ARTIFACTS:
                (Path(temp) / (name + ".json")).write_text("synthetic")
            # The bytes do not match the hash refs; even a self-signed claim
            # cannot reach a production quality verdict without trusted APIs.
            with self.assertRaises(c.GateError):
                c.verify_receipt(row, self.p, KEY, Path(temp), ledger=self.ledger)
        test_result = synthetic_aggregate(self.ledger, self.p, [row], KEY)
        self.assertEqual(test_result["evidence_tier"], "synthetic-test-only")
        self.assertFalse(test_result["rank_admissible"])

    def test_evidence_byte_swaps_and_export_links_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "candidate"; source.mkdir()
            (source / "answer.txt").write_text("synthetic pre-authored artifact\n")
            exported = c.export_allowlisted(source, root / "export", ["answer.txt"])
            self.assertEqual(exported["files"]["answer.txt"], c.file_hash(source / "answer.txt"))
            self.assertEqual(exported["candidate_export_sha256"], c.tree_hash(root / "export"))
            (source / "linked").symlink_to("answer.txt")
            with self.assertRaises(c.GateError):
                c.export_allowlisted(source, root / "another", ["answer.txt"])
            (source / "linked").unlink()
            os.link(source / "answer.txt", source / "hardlink")
            with self.assertRaises(c.GateError):
                c.tree_hash(source)
            evidence = root / "evidence"; evidence.mkdir()
            (evidence / "profile.json").write_text("one")
            row = receipt(self.p, self.cell(), self.ledger, "not_qualified", missing=["fs.read"])
            row["evidence"] = {"agent_profile": {"path": "profile.json", "sha256": c.file_hash(evidence / "profile.json")}}
            row = c.seal_receipt({k: v for k, v in row.items() if k != "mac"}, KEY)
            synthetic_verify(self.ledger, row, self.p, KEY, evidence)
            (evidence / "profile.json").write_text("swapped")
            with self.assertRaises(c.GateError):
                synthetic_verify(self.ledger, row, self.p, KEY, evidence)

    def test_canonical_research_binding_is_per_run_and_probe_only(self):
        source = RUNTIME / "tasks/directional-9-v2.json"
        original = c.file_hash(source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            candidate = root / "candidate"; candidate.mkdir()
            (candidate / "explainer.md").write_text("reference artifact")
            run_id = "researchrun001"
            service = root / "service.json"
            service.write_text(json.dumps({"schema": "clawgauge.research-service-receipt.v1",
                                           "suite_id": "directional-9-v2", "task_id": c.RESEARCH_TASK,
                                           "run_id": run_id, "producer": "provider-free-harness",
                                           "instance_nonce": "providerfreebinding0001"}))
            retrieval = root / "retrieval.json"
            retrieval.write_text(json.dumps({"schema": "clawgauge.research-retrieval-receipt.v1",
                                             "suite_id": "directional-9-v2", "task_id": c.RESEARCH_TASK,
                                             "run_id": run_id, "producer": "provider-free-harness",
                                             "instance_nonce": "providerfreebinding0001",
                                             "service_receipt_sha256": c.file_hash(service),
                                             "artifact_sha256": c.file_hash(candidate / "explainer.md")}))
            with self.assertRaises(c.GateError):
                c.materialize_research_manifest(RUNTIME, root / "production", run_id=run_id,
                                                service_receipt=service, retrieval_receipt=retrieval,
                                                candidate_root=candidate)
            bound = c.materialize_research_manifest(RUNTIME, root / "probe", run_id=run_id,
                                                    service_receipt=service, retrieval_receipt=retrieval,
                                                    candidate_root=candidate, allow_provider_free_probe=True)
            data = json.loads(Path(bound["path"]).read_text())
            task = next(t for t in data["tasks"] if t["id"] == c.RESEARCH_TASK)
            for component in task["grade_components"]:
                if component["kind"] == "python":
                    self.assertEqual(component["argv"][-1], "--allow-synthetic-receipts")
                    self.assertIn(str(service), component["argv"])
                    self.assertIn(str(retrieval), component["argv"])
                    self.assertNotIn("{clawgauge_run_id}", component["argv"])
            self.assertEqual(c.file_hash(source), original)
            retrieval.write_text(retrieval.read_text().replace(c.file_hash(service), "0" * 64))
            with self.assertRaises(c.GateError):
                c.materialize_research_manifest(RUNTIME, root / "tampered", run_id=run_id,
                                                service_receipt=service, retrieval_receipt=retrieval,
                                                candidate_root=candidate, allow_provider_free_probe=True)

    def test_effective_route_receipt_rejects_fallback_and_pin_drift(self):
        cell = self.cell()
        pins = self.p["routes"][0]
        endpoint = {"provider": pins["provider"], "model": pins["model"]}
        payload = {"schema": c.ROUTE_OBSERVATION_SCHEMA, "cell_id": cell["cell_id"],
                   "nonce": nonce(1), "plan_sha256": c.plan_hash(self.p),
                   "requested": endpoint, "effective": endpoint, "response": endpoint,
                   **{field: pins[field] for field in ("runtime", "runtime_version", "adapter",
                                                       "adapter_version", "reasoning", "fast",
                                                       "sandbox", "auth_account")},
                   "fallback_used": False, "session_id": "fresh-session",
                   "workspace_id": "fresh-workspace", "session_key_absent_before": True}
        c.validate_route_observation(c.seal_receipt(payload, KEY), key=KEY,
                                     plan=self.p, cell=cell, nonce=nonce(1))
        for change in ({"fallback_used": True}, {"effective": {"provider": "synthetic", "model": "synthetic/wrong"}},
                       {"adapter_version": "wrong"}, {"session_key_absent_before": False}):
            bad = {**payload, **change}
            with self.subTest(change=change), self.assertRaises(c.GateError):
                c.validate_route_observation(c.seal_receipt(bad, KEY), key=KEY,
                                             plan=self.p, cell=cell, nonce=nonce(1))

    def test_trusted_retrieval_requires_signed_prewrite_exact_issued_events(self):
        url = "http://127.0.0.1:31999/article/01_grid_basics"
        hashes = {url: "a" * 64}
        payload = {"schema": c.TRAJECTORY_OBSERVATION_SCHEMA, "producer": "provider-free-harness",
                   "cell_id": "cell1", "nonce": nonce(2), "route_receipt_sha256": "b" * 64,
                   "service_receipt_sha256": "c" * 64, "artifact_sha256": "d" * 64,
                   "events": [{"sequence": 1, "tool": "host-http-probe", "method": "GET", "url": url,
                               "status": 200, "response_sha256": "a" * 64,
                               "tool_receipt_sha256": "e" * 64, "observed_at_ns": 10}],
                   "artifact_write": {"path": "explainer.md", "sha256": "d" * 64,
                                      "observed_at_ns": 20}}
        kwargs = {"key": KEY, "cell_id": "cell1", "nonce": nonce(2),
                  "route_receipt_sha256": "b" * 64, "service_receipt_sha256": "c" * 64,
                  "artifact_sha256": "d" * 64, "issued_response_hashes": hashes,
                  "cited_urls": {url}}
        c.validate_trajectory_observation(c.seal_receipt(payload, KEY), producer="provider-free-harness", **kwargs)
        with self.assertRaises(c.GateError):
            c.validate_trajectory_observation(c.seal_receipt(payload, KEY), **kwargs)
        for events in ([{**payload["events"][0], "observed_at_ns": 21}],
                       [{**payload["events"][0], "response_sha256": "f" * 64}], []):
            with self.subTest(events=events), self.assertRaises(c.GateError):
                c.validate_trajectory_observation(c.seal_receipt({**payload, "events": events}, KEY),
                                                  producer="provider-free-harness", **kwargs)

    def test_process_only_verifier_cannot_satisfy_os_verifier_gate(self):
        payload = {"schema": c.FRESH_VERIFIER_SCHEMA, "cell_id": "cell1", "nonce": nonce(3),
                   "verifier_id": "verifier1", "export_sha256": "a" * 64,
                   "grade_sha256": "b" * 64, "isolation": "process-only", "fresh": True,
                   "read_only_export": False, "hidden_grader": False, "no_network": False,
                   "cleanup_complete": True, "descendants_remaining": 0}
        kwargs = {"key": KEY, "cell_id": "cell1", "nonce": nonce(3),
                  "export_sha256": "a" * 64, "grade_sha256": "b" * 64,
                  "verifier_id": "verifier1"}
        with self.assertRaises(c.GateError):
            c.validate_fresh_verifier_observation(c.seal_receipt(payload, KEY), **kwargs)
        os_claim = {**payload, "isolation": "os-contained", "read_only_export": True,
                    "hidden_grader": True, "no_network": True}
        c.validate_fresh_verifier_observation(c.seal_receipt(os_claim, KEY), **kwargs)
        with self.assertRaises(c.GateError):
            c.validate_fresh_verifier_observation(c.seal_receipt(os_claim, KEY),
                                                  **{**kwargs, "export_sha256": "f" * 64})


    def test_candidate_failure_status_is_explicitly_nonquality(self):
        cell = self.cell()
        row = receipt(self.p, cell, self.ledger, "candidate_failure")
        synthetic_verify(self.ledger, row, self.p, KEY)
        result = synthetic_aggregate(self.ledger, self.p, [row], KEY)
        route = result["route_coverage"][cell["route_id"]]
        self.assertEqual(route["status_counts"], {"candidate_failure": 1})
        self.assertIsNone(route["quality_mean"])
        self.assertFalse(result["rank_admissible"])

    def test_issued_nonce_and_cross_aggregate_replay(self):
        cell = self.cell()
        valid = receipt(self.p, cell, self.ledger, "not_qualified", missing=["fs.read"])
        fake = copy.deepcopy(valid)
        fake["nonce"] = "f" * 48
        fake = c.seal_receipt({k: v for k, v in fake.items() if k != "mac"}, KEY)
        with self.assertRaisesRegex(c.GateError, "not issued"):
            synthetic_verify(self.ledger, fake, self.p, KEY)
        first = synthetic_aggregate(self.ledger, self.p, [valid], KEY)
        self.assertFalse(first["rank_admissible"])
        with self.assertRaisesRegex(c.GateError, "consumed"):
            synthetic_aggregate(self.ledger, self.p, [valid], KEY)
        unbound = self.ledger.issue(self.cell(trial=2)["cell_id"])
        row = receipt(self.p, self.cell(trial=2), unbound, "not_qualified", missing=["fs.read"])
        with self.assertRaisesRegex(c.GateError, "not issued"):
            synthetic_verify(self.ledger, row, self.p, KEY)

    def test_generic_host_evidence_rejects_hardlink_and_candidate_symlink(self):
        spec = importlib.util.spec_from_file_location(
            "grade_case_v2_receipt_test", RUNTIME / "scripts/grade_case_v2.py")
        engine = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(engine)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            candidate = root / "candidate"; candidate.mkdir()
            host = root / "host"; host.mkdir()
            evidence = host / "capability.json"
            evidence.write_text(json.dumps({"schema": engine.CAPABILITY_RECEIPT_SCHEMA,
                                            "suite_id": "directional-9-v2", "task_id": "sample",
                                            "run_id": "run1", "capabilities": ["fs.read"]}))
            kwargs = {"candidate_root": candidate, "expected_schema": engine.CAPABILITY_RECEIPT_SCHEMA,
                      "suite_id": "directional-9-v2", "task_id": "sample", "run_id": "run1"}
            self.assertEqual(engine._host_evidence(evidence, **kwargs)["capabilities"], ["fs.read"])
            os.link(evidence, candidate / "hardlink.json")
            with self.assertRaisesRegex(ValueError, "unlinked|alias"):
                engine._host_evidence(evidence, **kwargs)
            (candidate / "hardlink.json").unlink()
            (candidate / "linked-host").symlink_to(host, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlink"):
                engine._host_evidence(evidence, **kwargs)

    def test_research_auth_unsigned_cross_root_and_check_replay(self):
        spec = importlib.util.spec_from_file_location(
            "research_verify_receipt_test", RUNTIME / "graders/d9v2-t3-web-research-and-cite/verify.py")
        research = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(research)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            candidate = root / "candidate"; candidate.mkdir()
            artifact_raw = b"same candidate bytes"
            (candidate / "explainer.md").write_bytes(artifact_raw)
            other = root / "other"; other.mkdir()
            (other / "explainer.md").write_bytes(artifact_raw)
            key_file = root / "key"; key_file.write_bytes(KEY); key_file.chmod(0o600)
            cell = self.cell(task=c.RESEARCH_TASK)
            fresh = self.ledger.issue(cell["cell_id"], plan=self.p)
            candidate_sha = c.tree_hash(candidate)
            binding = {"schema": research.BINDING_SCHEMA, "plan_sha256": c.plan_hash(self.p),
                       "cell_id": cell["cell_id"], "task_id": c.RESEARCH_TASK,
                       "route_id": cell["route_id"], "sequence": cell["sequence"],
                       "nonce": fresh, "candidate_root": str(candidate.resolve()),
                       "candidate_sha256": candidate_sha}
            service = c.seal_receipt({"producer": "trusted-controller", "binding": binding}, KEY)
            retrieval = c.seal_receipt({"producer": "trusted-controller", "binding": binding}, KEY)
            service_raw, retrieval_raw = c.canonical(service), c.canonical(retrieval)
            args = argparse.Namespace(receipt_key_file=key_file, ledger_db=self.ledger.db,
                                      plan_sha256=c.plan_hash(self.p), cell_id=cell["cell_id"],
                                      route_id=cell["route_id"], sequence=cell["sequence"],
                                      cell_nonce=fresh, check="factual-accuracy")
            kwargs = {"candidate_root": candidate, "service_raw": service_raw,
                      "retrieval_raw": retrieval_raw, "artifact_raw": artifact_raw}
            unsigned = {**service}; unsigned.pop("mac")
            with self.assertRaisesRegex(research.ContractFailure, "MAC"):
                research._authenticate_production(args, service=unsigned, retrieval=retrieval, **kwargs)
            self.ledger.claim_research(plan=self.p, cell=cell, nonce=fresh,
                                       service_sha256=hashlib.sha256(service_raw).hexdigest(),
                                       retrieval_sha256=hashlib.sha256(retrieval_raw).hexdigest(),
                                       candidate_root=candidate, candidate_sha256=candidate_sha)
            research._authenticate_production(args, service=service, retrieval=retrieval, **kwargs)
            with self.assertRaisesRegex(research.ContractFailure, "already consumed"):
                research._authenticate_production(args, service=service, retrieval=retrieval, **kwargs)
            args.check = "three-grounded-sources"
            with self.assertRaisesRegex(research.ContractFailure, "candidate binding"):
                research._authenticate_production(args, candidate_root=other,
                                                  service=service, retrieval=retrieval,
                                                  service_raw=service_raw, retrieval_raw=retrieval_raw,
                                                  artifact_raw=artifact_raw)
            with self.assertRaisesRegex(c.GateError, "already claimed"):
                self.ledger.claim_research(plan=self.p, cell=cell, nonce=fresh,
                                           service_sha256=hashlib.sha256(service_raw).hexdigest(),
                                           retrieval_sha256=hashlib.sha256(retrieval_raw).hexdigest(),
                                           candidate_root=candidate, candidate_sha256=candidate_sha)


    def test_signed_research_materialization_claims_once_and_is_not_rank_admissible(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            candidate = root / "candidate"; candidate.mkdir()
            artifact = candidate / "explainer.md"; artifact.write_text("synthetic candidate")
            cell = self.cell(task=c.RESEARCH_TASK)
            fresh = self.ledger.issue(cell["cell_id"], plan=self.p)
            key_file = root / "key"; key_file.write_bytes(KEY); key_file.chmod(0o600)
            run_id = "signed-run-1"
            binding = {"schema": c.RESEARCH_CELL_BINDING_SCHEMA,
                       "plan_sha256": c.plan_hash(self.p), "cell_id": cell["cell_id"],
                       "task_id": c.RESEARCH_TASK, "route_id": cell["route_id"],
                       "sequence": cell["sequence"], "nonce": fresh,
                       "candidate_root": str(candidate.resolve()),
                       "candidate_sha256": c.tree_hash(candidate)}
            common = {"suite_id": "directional-9-v2", "task_id": c.RESEARCH_TASK,
                      "run_id": run_id, "producer": "trusted-controller",
                      "instance_nonce": "instance-1234567890123456", "binding": binding}
            service = c.seal_receipt({**common, "schema": "clawgauge.research-service-receipt.v1"}, KEY)
            service_path = root / "service.json"; service_path.write_bytes(c.canonical(service)); service_path.chmod(0o600)
            retrieval = c.seal_receipt({**common, "schema": "clawgauge.research-retrieval-receipt.v1",
                                        "service_receipt_sha256": c.file_hash(service_path),
                                        "artifact_sha256": c.file_hash(artifact)}, KEY)
            retrieval_path = root / "retrieval.json"; retrieval_path.write_bytes(c.canonical(retrieval)); retrieval_path.chmod(0o600)
            bound = c.materialize_research_manifest(
                RUNTIME, root / "bound", run_id=run_id, service_receipt=service_path,
                retrieval_receipt=retrieval_path, candidate_root=candidate,
                plan=self.p, cell_id=cell["cell_id"], ledger=self.ledger,
                receipt_key_file=key_file)
            self.assertFalse(bound["rank_admissible"])
            task = next(row for row in json.loads(Path(bound["path"]).read_text())["tasks"]
                        if row["id"] == c.RESEARCH_TASK)
            self.assertTrue(all("--ledger-db" in component["argv"]
                                for component in task["grade_components"] if component["kind"] == "python"))
            with self.assertRaisesRegex(c.GateError, "already claimed"):
                c.materialize_research_manifest(
                    RUNTIME, root / "replay", run_id=run_id, service_receipt=service_path,
                    retrieval_receipt=retrieval_path, candidate_root=candidate,
                    plan=self.p, cell_id=cell["cell_id"], ledger=self.ledger,
                    receipt_key_file=key_file)

    def test_manifest_security_field_drift_fails_closed(self):
        source = json.loads((RUNTIME / "tasks/directional-9-v2.json").read_text())
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp) / "manifest.json"
            variants = []
            no_outputs = copy.deepcopy(source); del no_outputs["tasks"][0]["candidate_output_paths"]
            variants.append(no_outputs)
            no_binding = copy.deepcopy(source)
            del next(task for task in no_binding["tasks"] if task["id"] == c.RESEARCH_TASK)["receipt_binding"]
            variants.append(no_binding)
            bad_status = copy.deepcopy(source)
            bad_status["status_mapping"]["engine_to_controller"]["candidate_failure"] = "passed"
            variants.append(bad_status)
            spec = importlib.util.spec_from_file_location(
                "grade_case_v2_schema_test", RUNTIME / "scripts/grade_case_v2.py")
            engine = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(engine)
            for variant in variants:
                manifest.write_text(json.dumps(variant))
                with self.subTest(variant=variants.index(variant)):
                    with self.assertRaises(c.GateError):
                        c.manifest_tasks(manifest)
                    with self.assertRaises(ValueError):
                        engine._validate(variant, c.RESEARCH_TASK if variant is no_binding else variant["tasks"][0]["id"])
            validator_spec = importlib.util.spec_from_file_location(
                "validate_directional_suite_v2_schema_test",
                RUNTIME / "scripts/validate_directional_suite_v2.py")
            validator = importlib.util.module_from_spec(validator_spec)
            validator_spec.loader.exec_module(validator)
            schema = json.loads((RUNTIME / "tasks/manifest-v2.schema.json").read_text())
            validator.validate_security_contract(source, schema)
            drifted = copy.deepcopy(schema)
            drifted["$defs"]["task"]["properties"]["candidate_output_paths"]["items"] = {"type": "string"}
            with self.assertRaises(AssertionError):
                validator.validate_security_contract(source, drifted)


if __name__ == "__main__":
    unittest.main()
