"""Focused provider-free adversarial tests; every receipt here is synthetic and non-rank-admissible."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import generalized_campaign as g


class GeneralizedCampaignTests(unittest.TestCase):
    def setUp(self):
        self.protocol = g.load_protocol()
        self.plan = g.build_plan(self.protocol)
        self.scratch = tempfile.TemporaryDirectory(
            prefix="campaign-test-", dir=g.PROTOCOL.parent)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir(mode=0o700)
        self.ledger = g.NonceLedger(self.root / "ledger")
        self.key = os.urandom(32)

    def cell(self, stratum="python-operational-screen", route=None, task=None, attempt=1):
        for c in self.plan["cells"]:
            if c["stratum"] == stratum and c["attempt"] == attempt and \
               (route is None or c["route"] == route) and (task is None or c["task_id"] == task):
                return c
        raise AssertionError("missing fixture cell")

    def ref(self, cell, nonce, name, value):
        folder = self.artifacts / cell["cell_id"]
        folder.mkdir(exist_ok=True)
        suffix = ".json" if isinstance(value, dict) else ".bin"
        path = folder / (name + suffix)
        content = g.canonical(value) if isinstance(value, dict) else value
        path.write_bytes(content)
        return {"path": path.relative_to(self.artifacts).as_posix(), "sha256": g.sha(content)}

    def make(self, cell, status="failed", score=0.0, identity=None,
             canary_override=None):
        nonce = self.ledger.issue_test(self.plan, cell["cell_id"])
        ident = identity or cell["identity_namespace"]
        route = cell["route"]
        task = next(t for t in self.protocol["task_catalog"] if t["id"] == cell["task_id"])
        active = status != "not_qualified"
        r = {
            "schema": g.RECEIPT_SCHEMA, "plan_sha256": g.plan_hash(self.plan),
            "cell_id": cell["cell_id"], "nonce": nonce, "stratum": cell["stratum"],
            "task_id": cell["task_id"], "attempt": cell["attempt"], "route": route,
            "requested_route": route, "resolved_route": route if active else None,
            "response_route": route if active else None,
            "runtime": "test-runtime", "runtime_version": "1.0",
            "fallback_used": False, "status": status,
            "score": score if status in g.QUALITY_STATUSES else None,
            "model_calls": 1 if active else 0, "retry_count": 0,
            "session_id": "session-" + ident if active else None,
            "workspace_id": "workspace-" + ident if active else None,
            "export_id": "export-" + ident if active else None,
            "verifier_id": "verifier-" + ident if active else None,
            "grader_identity": "independent-coding-grader" if active else None,
            "output_sha256": None, "export_sha256": None,
            "toolchain_canary_sha256": None, "cleanup_sha256": None,
            "evidence": {}, "nq_reason": "toolchain-mismatch" if not active else None,
            "timeout_phase": "candidate" if status == "timeout" else None,
            "timed_out": status == "timeout", "producer": "synthetic-test-only",
        }
        if not active:
            if canary_override:
                e = {"schema": g.EVIDENCE_SCHEMA, "kind": "toolchain",
                     "producer": "trusted-host-observer", "cell_id": r["cell_id"],
                     "nonce": nonce, "passed": False, **canary_override}
                r["evidence"]["toolchain"] = self.ref(cell, nonce, "toolchain", e)
            return g.sign_test_receipt(r, self.key)
        common = {"schema": g.EVIDENCE_SCHEMA, "cell_id": r["cell_id"], "nonce": nonce}
        output = self.ref(cell, nonce, "output", b"candidate output " + nonce.encode())
        export = self.ref(cell, nonce, "export", b"allowlisted export " + nonce.encode())
        r["evidence"]["output"], r["evidence"]["export"] = output, export
        r["output_sha256"], r["export_sha256"] = output["sha256"], export["sha256"]
        route_obs = {**common, "kind": "route", "producer": "trusted-host-observer",
                     **{k: r[k] for k in ("requested_route", "resolved_route",
                                          "response_route", "runtime", "runtime_version",
                                          "fallback_used", "session_id", "workspace_id")}}
        canary = {**common, "kind": "toolchain", "producer": "trusted-host-observer",
                  "route": route, "language": task["language"], "observed_before_model": True,
                  "passed": True, "offline_public_check_passed": True,
                  "python_version": "3.13.0", "platform": "darwin", "arch": "arm64",
                  "node_version": "v24.15.0",
                  "node_sha256": task["runtime_requirements"].get("node_sha256"),
                  "typescript_compiler_version": task["runtime_requirements"].get("typescript", {}).get("version"),
                  "typescript_sha256": task["runtime_requirements"].get("typescript", {}).get("sha256"),
                  "local_tsc_build_passed": True}
        if canary_override:
            canary.update(canary_override)
        cleanup = {**common, "kind": "cleanup", "producer": "trusted-host-observer",
                   "complete": True, "descendants_remaining": 0,
                   "workspace_removed": True, "verifier_removed": True}
        verifier = {**common, "kind": "verifier", "producer": "independent-verifier",
                    "verifier_id": r["verifier_id"], "grader_identity": r["grader_identity"],
                    "separate_from_candidate": True, "export_sha256": r["export_sha256"]}
        for name, obj in (("route", route_obs), ("toolchain", canary),
                          ("cleanup", cleanup), ("verifier", verifier)):
            r["evidence"][name] = self.ref(cell, nonce, name, obj)
        r["toolchain_canary_sha256"] = r["evidence"]["toolchain"]["sha256"]
        r["cleanup_sha256"] = r["evidence"]["cleanup"]["sha256"]
        if status in g.QUALITY_STATUSES:
            grade = {**common, "kind": "grade", "producer": "independent-verifier",
                     **{k: r[k] for k in ("verifier_id", "grader_identity", "status",
                                          "score", "output_sha256", "export_sha256")}}
            r["evidence"]["grade"] = self.ref(cell, nonce, "grade", grade)
        return g.sign_test_receipt(r, self.key)

    def resign(self, receipt):
        return g.sign_test_receipt({k: v for k, v in receipt.items() if k != "mac"}, self.key)

    def verify(self, receipt):
        return g.validate_receipt(receipt, self.plan, self.protocol, self.key,
                                  self.artifacts, synthetic_test_only=True)

    def analyze(self, receipts, **kwargs):
        return g.analyze(self.plan, self.protocol, receipts, self.key,
                         self.artifacts, synthetic_test_only=True, **kwargs)

    def test_frozen_counts_and_generic_scheduler(self):
        self.assertEqual(len(self.protocol["routes"]), 13)
        self.assertEqual(len(self.protocol["task_catalog"]), 12)
        self.assertEqual(self.plan["counts"], {
            "python-operational-screen": 39,
            "python-reliability": 234,
            "typescript-separate": 234})
        self.assertEqual(len(self.plan["cells"]), 507)
        self.assertEqual(len({c["cell_id"] for c in self.plan["cells"]}), 507)
        self.assertEqual(len(g.balanced_rows(5)), 10)
        altered = copy.deepcopy(self.protocol)
        altered["routes"] = altered["routes"][:5]
        self.assertEqual(len(g.build_plan(altered)["cells"]), 195)
        self.assertTrue(all(c["max_attempts"] == 1 for c in self.plan["cells"]))

    def test_plan_tamper(self):
        bad = copy.deepcopy(self.plan)
        bad["cells"][0]["route"] = bad["cells"][1]["route"]
        with self.assertRaisesRegex(g.GateError, "plan tamper"):
            g.validate_plan(bad, self.protocol)

    def test_route_fallback_and_route_drift(self):
        receipt = self.make(self.cell())
        bad = self.resign({**receipt, "fallback_used": True})
        with self.assertRaisesRegex(g.GateError, "fallback"):
            self.verify(bad)
        bad = self.resign({**receipt, "response_route": "other/model"})
        with self.assertRaisesRegex(g.GateError, "route mismatch"):
            self.verify(bad)

    def test_duplicate_fresh_identity(self):
        first = self.make(self.cell(), identity="same")
        second = self.make(self.cell(route=self.plan["routes"][1]), identity="same")
        with self.assertRaisesRegex(g.GateError, "duplicate identity"):
            self.analyze([first, second])

    def test_missing_and_nq_are_not_zero_quality(self):
        nq = self.make(self.cell(), status="not_qualified")
        self.assertFalse(self.verify(nq))
        report = self.analyze([nq])
        self.assertEqual(report["cells_observed"], 1)
        self.assertEqual(report["screen_operational_routes_hypothetical"], [])
        self.assertFalse(report["rank_admissible"])
        self.assertIsNone(report["baseline_comparisons"][0]["cluster_statistics"])
        baseline = self.plan["routes"][0]
        task = self.protocol["strata"][1]["task_ids"][0]
        self.assertEqual(report["route_task_results"][baseline][task]["status_counts"], {"missing": 3})
        self.assertIsNone(report["route_task_results"][baseline][task]["quality_conditional_mean"])

    def test_timeout_is_noncompletion_not_imputed_quality(self):
        c = self.cell("python-reliability")
        receipt = self.make(c, status="timeout")
        self.assertTrue(self.verify(receipt))
        report = self.analyze([receipt])
        task = report["route_task_results"][c["route"]][c["task_id"]]
        self.assertEqual(task["completion_rate"], 0.0)
        self.assertIsNone(task["quality_conditional_mean"])
        self.assertFalse(report["rank_admissible"])
        bad = self.resign({**receipt, "timed_out": False})
        with self.assertRaisesRegex(g.GateError, "timeout"):
            self.verify(bad)

    def test_replay_is_one_time_across_batches(self):
        receipt = self.make(self.cell(), status="not_qualified")
        self.analyze([receipt], ledger=self.ledger)
        with self.assertRaisesRegex(g.GateError, "replayed"):
            self.analyze([receipt], ledger=self.ledger)

    def test_cross_cell_evidence_swap(self):
        first = self.make(self.cell())
        second = self.make(self.cell(route=self.plan["routes"][1]))
        swapped = copy.deepcopy(first)
        swapped["evidence"]["route"] = second["evidence"]["route"]
        swapped = self.resign(swapped)
        with self.assertRaisesRegex(g.GateError, "cross-cell"):
            self.verify(swapped)

    def test_selected_survivor_bias_rejected_even_for_failed_route(self):
        a = self.make(self.cell(), status="failed", score=0.0)
        b = self.make(self.cell(route=self.plan["routes"][1]), status="passed", score=1.0)
        report = self.analyze([a, b])
        self.assertEqual(report["screen_operational_routes_hypothetical"],
                         self.plan["routes"][:2])
        with self.assertRaisesRegex(g.GateError, "selected-survivor bias"):
            self.analyze([a, b], selected_routes=[self.plan["routes"][1]])

    def test_exact_typescript_toolchain_or_nq(self):
        c = self.cell("typescript-separate")
        bad = self.make(c, canary_override={"node_version": "v24.14.0"})
        with self.assertRaisesRegex(g.GateError, "TypeScript toolchain"):
            self.verify(bad)
        wrong_compiler = self.make(self.cell("typescript-separate", attempt=2),
                                   canary_override={"typescript_compiler_version": "5.9.3"})
        with self.assertRaisesRegex(g.GateError, "TypeScript toolchain"):
            self.verify(wrong_compiler)
        wrong_hash = self.make(self.cell("typescript-separate", attempt=3),
                               canary_override={"typescript_sha256": "0" * 64})
        with self.assertRaisesRegex(g.GateError, "TypeScript toolchain"):
            self.verify(wrong_hash)
        c2 = self.cell("typescript-separate", route=self.plan["routes"][1])
        nq = self.make(c2, status="not_qualified",
                       canary_override={"node_version": "v24.14.0"})
        self.assertFalse(self.verify(nq))
        self.assertFalse(self.analyze([nq])["rank_admissible"])

    def test_partial_intersection_never_ranks(self):
        baseline = self.protocol["baseline_route"]
        challenger = self.plan["routes"][1]
        a = self.make(self.cell("python-reliability", route=baseline))
        b = self.make(self.cell("python-reliability", route=challenger))
        report = self.analyze([a, b])
        completion = next(c for c in report["baseline_comparisons"]
                          if c["endpoint"] == "completion" and c["route"] == challenger)
        self.assertEqual(completion["matched_runnable_attempts"], 1)
        self.assertFalse(completion["full_matched_intersection"])
        self.assertIsNone(completion["cluster_statistics"])
        self.assertEqual(completion["decision"], "withheld")

    def test_protocol_rejects_wrong_multiplicity_analyzer_and_grader_tree(self):
        def load_mutated(protocol):
            path = self.root / "protocol-mutant.json"
            path.write_text(json.dumps(protocol, indent=2) + "\n")
            with patch.object(g, "FROZEN_PROTOCOL_SHA256", g.file_hash(path)):
                return g.load_protocol(path)

        bad = copy.deepcopy(self.protocol)
        bad["statistics"]["multiplicity"] = bad["statistics"]["multiplicity"].replace("24", "22")
        with self.assertRaisesRegex(g.GateError, "multiplicity"):
            load_mutated(bad)
        bad = copy.deepcopy(self.protocol)
        bad["source_pins"]["campaign_analyzer_sha256"] = "0" * 64
        with self.assertRaisesRegex(g.GateError, "campaign_analyzer"):
            load_mutated(bad)
        bad = copy.deepcopy(self.protocol)
        manifest = json.loads((g.ROOT / bad["source_pins"]["coding_manifest_path"]).read_text())
        manifest["tasks"][0]["grader_tree_sha256"] = "0" * 64
        manifest_path = self.root / "manifest-tree-mutant.json"
        manifest_path.write_text(json.dumps(manifest))
        bad["source_pins"]["coding_manifest_path"] = str(manifest_path.relative_to(g.ROOT))
        bad["source_pins"]["coding_manifest_sha256"] = g.file_hash(manifest_path)
        with self.assertRaisesRegex(g.GateError, "Coding case/grader tree drift"):
            load_mutated(bad)

    def test_multiplicity_and_small_cluster_precision(self):
        self.assertEqual(g.holm([0.01, 0.04, None]), [0.03, 0.08, None])
        stats = g._cluster_stats([0.3] * 6, 0.1)
        self.assertEqual(stats["sign_flip_p"], 0.03125)
        adjusted = g.holm([0.03125] * 24)
        self.assertTrue(all(x > 0.05 for x in adjusted))
        self.assertEqual(len(self.analyze([])["baseline_comparisons"]), 24)

    def test_current_active_baseline_and_frontier_candidate_are_distinct(self):
        self.assertEqual(self.protocol["baseline_route"], "openai/gpt-5.6-sol")
        self.assertEqual(self.protocol["routes"][0], {
            "route": "openai/gpt-5.6-sol", "class": "current-active-openai-baseline"})
        self.assertEqual(self.protocol["routes"][1], {
            "route": "openai/gpt-6-sol", "class": "frontier-proprietary"})
        comparison_routes = {c["route"] for c in self.analyze([])["baseline_comparisons"]}
        self.assertIn("openai/gpt-6-sol", comparison_routes)
        self.assertNotIn("openai/gpt-5.6-sol", comparison_routes)

    def test_exact_preflight_is_privacy_safe_and_not_reachability_proof(self):
        path = g.ROOT / self.protocol["source_pins"]["inventory_manifest_path"]
        inventory = json.loads(path.read_text())
        self.assertEqual(inventory["status"]["resolved_default_route"],
                         self.protocol["baseline_route"])
        self.assertEqual(inventory["calls_executed"], 0)
        self.assertFalse(inventory["rank_admissible"])
        self.assertEqual(len(inventory["routes"]), 13)
        for row in inventory["routes"]:
            self.assertEqual(row["availability_semantics"],
                             "catalog_or_config_only_not_provider_reachability")
            self.assertTrue(row["configured_available"])
            self.assertGreater(row["context_window_tokens"], 0)
            self.assertEqual(row["declared_image_input"],
                             row["declared_input"] == "text+image")
            self.assertEqual(set(row["auth"]), {
                "provider", "effective_source_kind", "profile_store_present",
                "profile_count", "profile_kind_counts", "environment_source_present",
                "provider_config_source_present"})
            self.assertEqual(set(row["capability_evidence"].values()),
                             {"unverified_live_canary_required"})
        self.assertNotIn('"labels"', path.read_text())
        self.assertNotIn('"storePath"', path.read_text())

    def test_inactive_agent_specs_have_strict_route_and_nq_conditions(self):
        path = g.ROOT / self.protocol["source_pins"]["agent_specs_index_path"]
        index = json.loads(path.read_text())
        self.assertEqual(index["route_count"], 13)
        self.assertFalse(index["active"])
        self.assertFalse(index["live_config_written"])
        seen = {k: set() for k in ("agent_id", "workspace", "session_namespace", "export_namespace")}
        for item in index["specs"]:
            spec = json.loads((g.ROOT / item["path"]).read_text())
            agent = spec["openclaw_config_fragment"]["agents"]["entries"][spec["agent_id"]]
            self.assertEqual(agent["model"], {"primary": item["route"], "fallbacks": []})
            self.assertTrue(spec["no_model_substitution"])
            self.assertFalse(spec["fallback_allowed"])
            self.assertEqual(set(spec["conditions"]), g.CONDITIONS)
            self.assertTrue(all(c["status"] == "NQ" and
                                c["unsupported_behavior"] == "pre_model_NQ_zero_calls_no_emulation"
                                for c in spec["conditions"].values()))
            self.assertIsNone(spec["conditions"]["no-tools"]["config_overlay"])
            self.assertFalse(spec["conditions"]["no-tools"]["supported_by_declarative_agent_config"])
            for key in seen:
                self.assertNotIn(spec[key], seen[key])
                seen[key].add(spec[key])

    def test_refusal_is_a_runnable_noncompletion(self):
        c = self.cell("python-reliability")
        receipt = self.make(c, status="refused")
        self.assertTrue(self.verify(receipt))
        row = self.analyze([receipt])["route_task_results"][c["route"]][c["task_id"]]
        self.assertEqual(row["completion_rate"], 0.0)
        self.assertIsNone(row["quality_conditional_mean"])

    def test_output_export_and_grade_hashes_are_bound(self):
        receipt = self.make(self.cell(), status="passed", score=1.0)
        bad = self.resign({**receipt, "export_sha256": "0" * 64})
        with self.assertRaisesRegex(g.GateError, "hash binding"):
            self.verify(bad)
        output_file = self.artifacts / receipt["evidence"]["output"]["path"]
        output_file.write_bytes(b"tampered")
        with self.assertRaisesRegex(g.GateError, "byte hash mismatch"):
            self.verify(receipt)

    def test_counterbalanced_positions_and_pair_order(self):
        routes = self.plan["routes"]
        n = len(routes)
        blocks = len(self.plan["cells"]) // n
        positions = {}
        pair = {}
        for c in self.plan["cells"]:
            k = (c["route"], c["position"])
            positions[k] = positions.get(k, 0) + 1
        self.assertLessEqual(max(positions.values()) - min(positions.values()), 1)
        for block_no in range(blocks):
            block = self.plan["cells"][block_no*n:(block_no+1)*n]
            order = [c["route"] for c in block]
            self.assertEqual(len(set(order)), n)
            for i, left in enumerate(order):
                for right in order[i+1:]:
                    pair[left, right] = pair.get((left, right), 0) + 1
        self.assertLessEqual(max(abs(pair.get((a, b), 0) - pair.get((b, a), 0))
                                 for a in routes for b in routes if a != b), 3)

    def test_cluster_t_inference_and_holm_are_distinct_from_sign_flip(self):
        stats = g._cluster_stats([0.20, 0.25, 0.30, 0.22, 0.28, 0.26], 0.10)
        self.assertLess(stats["student_t_p"], 0.002)
        self.assertEqual(stats["sign_flip_p"], 0.03125)
        self.assertGreater(stats["ci95"][0], 0.10)
        self.assertLess(g.holm([stats["student_t_p"]] * 22)[0], 0.05)

    def test_synthetic_receipt_cannot_claim_rank(self):
        receipt = self.make(self.cell(), status="passed", score=1.0)
        self.assertTrue(self.verify(receipt))
        report = self.analyze([receipt])
        self.assertEqual(report["evidence_tier"], "synthetic-test-only")
        self.assertFalse(report["rank_admissible"])
        self.assertEqual(report["candidate_calls_executed_by_this_tool"], 0)


if __name__ == "__main__":
    unittest.main()
