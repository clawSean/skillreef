#!/usr/bin/env python3
"""Provider-free adversarial regressions for v2 receipt and ledger admission.

These fixtures deliberately self-sign with a synthetic key. They exercise the
contract boundaries, not production observation or rank admission.
"""

from __future__ import annotations

import copy
import os
import tempfile
import unittest
from pathlib import Path

import v2_controller as c


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "resources/clawosseum-runtime"
KEY = b"synthetic-receipt-ledger-test-key-0123456789abcdef"


def routes() -> list[dict]:
    return [{
        "id": f"r{i}", "provider": "synthetic", "model": f"synthetic/m{i}",
        "runtime": "synthetic", "runtime_version": "0-test", "adapter": "synthetic",
        "adapter_version": "0-test", "reasoning": "none", "fast": False,
        "fallback": False, "sandbox": "synthetic", "auth_account": "none",
    } for i in range(4)]


def nq_receipt(plan: dict, cell: dict, nonce: str) -> dict:
    """Valid synthetic non-quality receipt for testing issuance/consumption."""
    route = next(row for row in plan["routes"] if row["id"] == cell["route_id"])
    payload = {
        "schema": c.RECEIPT_SCHEMA,
        "plan_sha256": c.plan_hash(plan),
        "asset_contract_sha256": c.digest(plan["asset_contract"]),
        "cell_id": cell["cell_id"],
        "sequence": cell["sequence"],
        "task_id": cell["task_id"],
        "trial": cell["trial"],
        "route_id": cell["route_id"],
        "route_pins": route,
        "nonce": nonce,
        "status": "not_qualified",
        "score": None,
        "missing_capabilities": [plan["task_requirements"][cell["task_id"]][0]], "nq_reasons": [],
        "model_calls": 0,
        "retry_count": 0,
        "components": [],
        "session_id": None,
        "workspace_id": None,
        "seed_sha256": None,
        "candidate_snapshot_sha256": None,
        "candidate_export_sha256": None,
        "verifier": None,
        "cleanup": {"complete": True, "descendants_remaining": 0,
                    "receipt_sha256": "b" * 64},
        "timing": {"cell_budget_seconds": 720, "cleanup_grace_seconds": 10,
                   "elapsed_seconds": 0, "timed_out": False},
        "evidence": {},
    }
    return c.seal_receipt(payload, KEY)


class ReceiptLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="d9v2-receipt-ledger-")
        self.root = Path(self.temp.name)
        self.plan = c.make_plan("receipt-ledger-regression", routes(), RUNTIME)
        self.ledger_root = self.root / "ledger"
        self.ledger = c.CellLedger(self.ledger_root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cell(self, *, task: str | None = None, trial: int = 1) -> dict:
        task = task or self.plan["task_ids"][0]
        return next(row for row in self.plan["cells"]
                    if row["route_id"] == "r0" and row["task_id"] == task
                    and row["trial"] == trial)

    def issue_nq(self, cell: dict) -> dict:
        return nq_receipt(self.plan, cell,
                          self.ledger.issue(cell["cell_id"], plan=self.plan))

    def aggregate(self, receipts: list[dict], ledger: c.CellLedger | None = None) -> dict:
        return c.aggregate(self.plan, receipts, KEY, ledger=ledger or self.ledger,
                           synthetic_test_only=True)

    def test_consumed_receipt_stays_consumed_after_reopening_ledger(self) -> None:
        cell = self.cell()
        receipt = self.issue_nq(cell)
        self.assertFalse(self.aggregate([receipt])["rank_admissible"])
        reopened = c.CellLedger(self.ledger_root)
        with self.assertRaisesRegex(c.GateError, "consumed"):
            c.verify_receipt(receipt, self.plan, KEY, ledger=reopened,
                             synthetic_test_only=True)
        with self.assertRaisesRegex(c.GateError, "duplicate"):
            reopened.issue(cell["cell_id"], plan=self.plan)

    def test_batch_consumption_rolls_back_if_later_update_fails(self) -> None:
        receipt = self.issue_nq(self.cell())
        # Exercise the durable transaction itself: aggregate detects duplicate
        # cells earlier, but a racing/replayed update must still roll back.
        with self.assertRaisesRegex(c.GateError, "consumed"):
            self.ledger.consume_batch([receipt, receipt], self.plan)
        reopened = c.CellLedger(self.ledger_root)
        result = self.aggregate([receipt], reopened)
        self.assertEqual(result["cells_observed"], 1)
        with self.assertRaisesRegex(c.GateError, "consumed"):
            self.aggregate([receipt], reopened)

    def test_valid_mac_cannot_rebind_an_issued_nonce_to_another_plan(self) -> None:
        cell = self.cell()
        fresh = self.ledger.issue(cell["cell_id"], plan=self.plan)
        altered = copy.deepcopy(self.plan)
        altered["routes"][0]["model"] = "synthetic/changed-model"
        c.validate_plan(altered)
        self.assertNotEqual(c.plan_hash(altered), c.plan_hash(self.plan))
        forged = nq_receipt(altered, cell, fresh)
        with self.assertRaisesRegex(c.GateError, "not issued"):
            c.verify_receipt(forged, altered, KEY, ledger=self.ledger,
                             synthetic_test_only=True)
        self.assertEqual(self.aggregate([nq_receipt(self.plan, cell, fresh)])
                         ["cells_observed"], 1)

    def test_research_claim_needs_exact_issuance_and_survives_reopen(self) -> None:
        cell = self.cell(task=c.RESEARCH_TASK)
        candidate = self.root / "candidate"
        candidate.mkdir()
        (candidate / "explainer.md").write_text("synthetic research artifact")
        candidate_sha = c.tree_hash(candidate)
        issued = self.ledger.issue(cell["cell_id"], plan=self.plan)
        kwargs = {
            "plan": self.plan, "cell": cell, "service_sha256": "a" * 64,
            "retrieval_sha256": "b" * 64, "candidate_root": candidate,
            "candidate_sha256": candidate_sha,
        }
        with self.assertRaisesRegex(c.GateError, "not issued"):
            self.ledger.claim_research(nonce="f" * 48, **kwargs)
        self.ledger.claim_research(nonce=issued, **kwargs)
        reopened = c.CellLedger(self.ledger_root)
        with self.assertRaisesRegex(c.GateError, "already claimed"):
            reopened.claim_research(nonce=issued, **kwargs)

    def _signed_research_pair(self, candidate: Path, cell: dict, nonce: str,
                              *, binding_changes: dict | None = None,
                              artifact_sha: str | None = None,
                              stem: str = "pair") -> tuple[Path, Path]:
        binding = {
            "schema": c.RESEARCH_CELL_BINDING_SCHEMA,
            "plan_sha256": c.plan_hash(self.plan),
            "cell_id": cell["cell_id"],
            "task_id": c.RESEARCH_TASK,
            "route_id": cell["route_id"],
            "sequence": cell["sequence"],
            "nonce": nonce,
            "candidate_root": str(candidate.resolve()),
            "candidate_sha256": c.tree_hash(candidate),
        }
        binding.update(binding_changes or {})
        common = {
            "suite_id": "directional-9-v2",
            "task_id": c.RESEARCH_TASK,
            "run_id": "signed-test-run",
            "producer": "trusted-controller",
            "instance_nonce": "instance-1234567890123456",
            "binding": binding,
        }
        service = c.seal_receipt({
            **common, "schema": "clawgauge.research-service-receipt.v1",
        }, KEY)
        service_path = self.root / f"{stem}-service.json"
        service_path.write_bytes(c.canonical(service))
        service_path.chmod(0o600)
        retrieval = c.seal_receipt({
            **common, "schema": "clawgauge.research-retrieval-receipt.v1",
            "service_receipt_sha256": c.file_hash(service_path),
            "artifact_sha256": artifact_sha or c.file_hash(candidate / "explainer.md"),
        }, KEY)
        retrieval_path = self.root / f"{stem}-retrieval.json"
        retrieval_path.write_bytes(c.canonical(retrieval))
        retrieval_path.chmod(0o600)
        return service_path, retrieval_path

    def _materialize(self, candidate: Path, cell: dict, service: Path,
                     retrieval: Path, key_file: Path, destination: str) -> dict:
        return c.materialize_research_manifest(
            RUNTIME, self.root / destination, run_id="signed-test-run",
            service_receipt=service, retrieval_receipt=retrieval,
            candidate_root=candidate, plan=self.plan, cell_id=cell["cell_id"],
            ledger=self.ledger, receipt_key_file=key_file)

    def test_signed_but_wrong_research_binding_cannot_claim_cell(self) -> None:
        candidate = self.root / "candidate"
        candidate.mkdir()
        (candidate / "explainer.md").write_text("synthetic research artifact")
        cell = self.cell(task=c.RESEARCH_TASK)
        fresh = self.ledger.issue(cell["cell_id"], plan=self.plan)
        key_file = self.root / "key"
        key_file.write_bytes(KEY)
        key_file.chmod(0o600)
        changes = [
            {"plan_sha256": "0" * 64},
            {"cell_id": self.cell(task=c.RESEARCH_TASK, trial=2)["cell_id"]},
            {"route_id": "r1"},
            {"sequence": cell["sequence"] + 1},
            {"nonce": "f" * 48},
            {"candidate_root": str(self.root / "other")},
            {"candidate_sha256": "0" * 64},
        ]
        for index, change in enumerate(changes):
            service, retrieval = self._signed_research_pair(
                candidate, cell, fresh, binding_changes=change, stem=f"bad-{index}")
            reason = ("not issued" if "nonce" in change else
                      "unauthenticated or mismatched research receipt")
            with self.subTest(change=change), self.assertRaisesRegex(c.GateError, reason):
                self._materialize(candidate, cell, service, retrieval, key_file,
                                  f"bad-bound-{index}")
        service, retrieval = self._signed_research_pair(
            candidate, cell, fresh, artifact_sha="0" * 64, stem="bad-artifact")
        with self.assertRaisesRegex(c.GateError, "artifact"):
            self._materialize(candidate, cell, service, retrieval, key_file,
                              "bad-artifact-bound")
        service, retrieval = self._signed_research_pair(
            candidate, cell, fresh, stem="valid")
        result = self._materialize(candidate, cell, service, retrieval, key_file,
                                   "valid-bound")
        self.assertEqual(result["evidence_tier"], "authenticated-contract-only")
        self.assertFalse(result["rank_admissible"])

    def test_candidate_key_and_ledger_aliases_are_rejected_before_claim(self) -> None:
        candidate = self.root / "candidate"
        candidate.mkdir()
        (candidate / "explainer.md").write_text("synthetic research artifact")
        cell = self.cell(task=c.RESEARCH_TASK)
        fresh = self.ledger.issue(cell["cell_id"], plan=self.plan)
        key_file = self.root / "key"
        key_file.write_bytes(KEY)
        key_file.chmod(0o600)
        service, retrieval = self._signed_research_pair(
            candidate, cell, fresh, stem="alias")
        for label, host_file in (("key", key_file), ("ledger", self.ledger.db)):
            alias = candidate / f"{label}-hardlink"
            os.link(host_file, alias)
            try:
                with self.subTest(alias=label), self.assertRaisesRegex(
                        c.GateError, "hardlinked"):
                    self._materialize(candidate, cell, service, retrieval,
                                      key_file, f"{label}-bound")
            finally:
                alias.unlink()
        service.chmod(0o644)
        try:
            with self.assertRaisesRegex(c.GateError, "private"):
                self._materialize(candidate, cell, service, retrieval,
                                  key_file, "public-receipt-bound")
        finally:
            service.chmod(0o600)
        result = self._materialize(candidate, cell, service, retrieval,
                                   key_file, "alias-free-bound")
        self.assertFalse(result["rank_admissible"])


if __name__ == "__main__":
    unittest.main()
