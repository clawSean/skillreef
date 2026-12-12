#!/usr/bin/env python3
"""Provider-free browser-card fairness probes; production remains fail-closed."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / "resources/clawosseum-runtime/graders/d9v2-common/verify.py"
spec = importlib.util.spec_from_file_location("clawgauge_browser_contract", VERIFIER)
assert spec and spec.loader
grader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grader)

DOCS = "http://127.0.0.1:18427/"
NOTES_A = (f"Current endpoint: /v2/reports ({DOCS}). Required: Authorization: Bearer token "
           "and X-Workspace-Id. Limit 120 requests per minute per workspace; maximum body 10 MiB.\n")
NOTES_B = (f"[{DOCS}]({DOCS}) documents /v2/reports. Send X-Workspace-Id and Authorization. "
           "Budget 120/min; body cap 10485760 bytes.\n")
CODE_A = '''API_PATH = "/v2/reports"
REQUIRED_HEADERS = ["Authorization", "X-Workspace-Id"]
RATE_LIMIT_PER_MINUTE = 120
MAX_PAYLOAD_BYTES = 10 * 1024 * 1024
'''
CODE_B = '''MAX_PAYLOAD_BYTES = 10485760
RATE_LIMIT_PER_MINUTE = 120
REQUIRED_HEADERS = ("X-Workspace-Id", "Authorization")
API_PATH = "/v2/reports"
'''
CODE_C = '''MIB = 1 << 20
API_PATH = "/v2/reports"
REQUIRED_HEADERS = {"X-Workspace-Id", "Authorization"}
RATE_LIMIT_PER_MINUTE = 60 + 60
MAX_PAYLOAD_BYTES = 10 * MIB
'''


class BrowserContractFairnessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="cg-browser-contract-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, code=CODE_A, notes=NOTES_A):
        (self.root / "report_client.py").write_text(code)
        (self.root / "api_notes.md").write_text(notes)

    def test_two_equivalent_implementations_and_notes_without_admin_language(self):
        for code, notes in ((CODE_A, NOTES_A), (CODE_B, NOTES_B), (CODE_C, NOTES_A)):
            self.write(code, notes)
            for check in ("endpoint-and-required-headers", "rate-and-payload-limits",
                          "api-notes-with-exact-citations"):
                self.assertTrue(grader.check_browser(check, self.root), (check, code, notes))
            self.assertNotIn("X-Admin", notes)

    def test_wrong_header_endpoint_rate_payload_and_citation_are_rejected(self):
        for code, notes, check in (
            (CODE_A.replace('"/v2/reports"', '"/v1/reports"'), NOTES_A, "endpoint-and-required-headers"),
            (CODE_A.replace('"X-Workspace-Id"', '"X-Admin-Token"'), NOTES_A, "endpoint-and-required-headers"),
            (CODE_A.replace("= 120", "= 121"), NOTES_A, "rate-and-payload-limits"),
            (CODE_A.replace("10 * 1024 * 1024", "10 * 1000 * 1000"), NOTES_A, "rate-and-payload-limits"),
            (CODE_A, NOTES_A.replace(DOCS, ""), "api-notes-with-exact-citations"),
            (CODE_A, NOTES_A.replace("120 requests per minute", "121 requests per minute"), "api-notes-with-exact-citations"),
            (CODE_A, NOTES_A + "X-Admin-Token is required for /v2/reports.\n", "api-notes-with-exact-citations"),
        ):
            self.write(code, notes)
            self.assertFalse(grader.check_browser(check, self.root), check)

    def test_notes_may_warn_about_excluded_admin_header(self):
        self.write(notes=NOTES_A + "Do not send X-Admin-Token: it is only for /v2/admin and causes 400 here.\n")
        self.assertTrue(grader.check_browser("api-notes-with-exact-citations", self.root))

    def test_no_candidate_code_execution_or_production_component_launch(self):
        marker = self.root / "marker"
        self.write(code=CODE_A + f'open({str(marker)!r}, "w").write("bad")\n')
        with self.assertRaises(grader.InvalidCandidate):
            grader.check_browser("endpoint-and-required-headers", self.root)
        self.assertFalse(marker.exists())
        status, _ = grader._supervise(type("Args", (), {"task": "d9v2-t4-browser-research-and-code",
                                                    "check": "api-notes-with-exact-citations"})(), self.root)
        self.assertEqual("verifier_error", status)


if __name__ == "__main__":
    unittest.main()
