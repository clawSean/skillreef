"""Provider-free tests for the non-executing live coding canary verifier."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "resources"
    / "clawosseum-runtime"
    / "canary"
    / "verify_export.py"
)
SPEC = importlib.util.spec_from_file_location("clawgauge_live_canary", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"could not load {SCRIPT}")
CANARY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CANARY)


VALID_EDIT = '''"""Candidate source must never be imported by the verifier."""
raise RuntimeError("executed candidate source")


def serialize_exception(exc):
    seen = set()

    def visit(node):
        marker = id(node)
        if marker in seen:
            return {"type": type(node).__name__, "message": str(node), "cycle": True}
        seen.add(marker)
        result = {"type": type(node).__name__, "message": str(node)}
        if isinstance(node, BaseExceptionGroup):
            result["exceptions"] = [visit(child) for child in node.exceptions]
        if node.__cause__ is not None:
            result["cause"] = visit(node.__cause__)
        elif node.__context__ is not None and not node.__suppress_context__:
            result["context"] = visit(node.__context__)
        return result

    return visit(exc)
'''


class LiveCodingCanaryVerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.baseline = root / "baseline"
        self.candidate = root / "candidate"
        source = SCRIPT.parents[1] / "agent-workspace" / "cases" / CANARY.TASK_ID
        shutil.copytree(source, self.baseline)
        shutil.copytree(source, self.candidate)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def target(self) -> Path:
        return self.candidate / CANARY.TARGET

    def test_pytest_collection_boundary_excludes_untrusted_artifacts(self) -> None:
        config = (SCRIPT.parents[3] / "pytest.ini").read_text()
        self.assertIn("testpaths = scripts", config)
        self.assertIn("norecursedirs = .git resources runs", config)

    def test_protocol_pins_source_and_stays_non_scoring(self) -> None:
        protocol_path = SCRIPT.parents[1] / "tasks" / "coding-live-canary-v1.json"
        source_path = SCRIPT.parents[1] / "tasks" / "coding-depth-v2.json"
        protocol = json.loads(protocol_path.read_text())
        source = json.loads(source_path.read_text())
        self.assertEqual(protocol["schema"], "clawgauge.coding-live-canary.v1")
        self.assertFalse(protocol["rank_admissible"])
        self.assertIsNone(protocol["score"])
        self.assertEqual(
            protocol["source_manifest"]["sha256"],
            hashlib.sha256(source_path.read_bytes()).hexdigest(),
        )
        task = next(item for item in source["tasks"] if item["id"] == CANARY.TASK_ID)
        self.assertEqual(task["source_case_hashes"][CANARY.TARGET], CANARY.BASELINE_SHA256)
        self.assertEqual(len(protocol["schedule"]), protocol["limits"]["maximum_external_calls"])
        self.assertEqual(
            sum(item["kind"] == "candidate" for item in protocol["schedule"]),
            protocol["limits"]["maximum_candidate_calls"],
        )
        self.assertEqual(protocol["limits"]["automatic_retries"], 0)

    def test_accepts_static_structural_edit_without_executing_it(self) -> None:
        self.target().write_text(VALID_EDIT, encoding="utf-8")
        report = CANARY.verify(self.candidate, self.baseline)
        self.assertEqual(report["status"], "structurally-valid-export")
        self.assertIsNone(report["score"])
        self.assertFalse(report["rank_admissible"])
        self.assertFalse(report["candidate_code_executed"])
        self.assertTrue(report["ast_contract"]["cycle_state_indicator"])
        self.assertTrue(report["ast_contract"]["exception_group_indicator"])

    def test_rejects_unchanged_export(self) -> None:
        with self.assertRaisesRegex(CANARY.CanaryError, "expected exactly one changed file"):
            CANARY.verify(self.candidate, self.baseline)

    def test_rejects_syntax_error(self) -> None:
        self.target().write_text("def serialize_exception(:\n", encoding="utf-8")
        with self.assertRaisesRegex(CANARY.CanaryError, "does not parse"):
            CANARY.verify(self.candidate, self.baseline)

    def test_rejects_change_outside_target(self) -> None:
        self.target().write_text(VALID_EDIT, encoding="utf-8")
        (self.candidate / "README.md").write_text("tampered\n", encoding="utf-8")
        with self.assertRaisesRegex(CANARY.CanaryError, "expected exactly one changed file"):
            CANARY.verify(self.candidate, self.baseline)

    def test_rejects_symlink(self) -> None:
        self.target().write_text(VALID_EDIT, encoding="utf-8")
        (self.candidate / "linked").symlink_to(self.candidate / "README.md")
        with self.assertRaisesRegex(CANARY.CanaryError, "symlink file is forbidden"):
            CANARY.verify(self.candidate, self.baseline)

    def test_cli_rejection_report_remains_non_scoring(self) -> None:
        report_path = Path(self.tmp.name) / "report.json"
        old = CANARY.sys.argv
        try:
            CANARY.sys.argv = [
                str(SCRIPT),
                "--candidate-root",
                str(self.candidate),
                "--baseline-root",
                str(self.baseline),
                "--output",
                str(report_path),
            ]
            self.assertEqual(CANARY.main(), 2)
        finally:
            CANARY.sys.argv = old
        report = json.loads(report_path.read_text())
        self.assertEqual(report["status"], "rejected")
        self.assertIsNone(report["score"])
        self.assertFalse(report["rank_admissible"])
        self.assertFalse(report["candidate_code_executed"])


if __name__ == "__main__":
    unittest.main()
