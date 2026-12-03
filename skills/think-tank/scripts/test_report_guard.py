#!/usr/bin/env python3
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("guard", Path(__file__).with_name("report_guard.py"))
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "run"
        subprocess.run([sys.executable, guard.__file__, "init", str(self.root),
                        "--seat", "evidence", "--seat", "risk",
                        "--chat-id=-123", "--thread-id", "8", "--account", "test"], check=True, capture_output=True)
        self.path = self.root / "manifest.json"
        self.data = guard.read(self.path)
        self.rid = self.data["run_id"]

    def report(self, seat=0, marker=None):
        s = self.data["seats"][seat]
        path = self.root / s["report"]
        path.write_text(f'RUN {self.rid}\nSEAT {s["name"]}\nActual evidence.\nEND {marker or s["marker"]}\n')
        return path

    def envelope(self):
        return dict(run_id=self.rid, sent_at=guard.datetime.now(guard.timezone.utc).isoformat(),
                    message="Explicit test outcome",
                    response=dict(ok=True, messageId="42", chatId="-123", receipt=dict(threadId="8")))

    def result(self, **changes):
        result = dict(run_id=self.rid, outcome="failed", receipt=self.envelope())
        result.update(changes)
        (self.root / "final.md").write_text("Explicit test outcome")
        guard.atomic(self.root / "delivery.json", result)

    def test_missing_reports_are_visible(self):
        self.assertIn("0/2", guard.check(self.path, self.rid))

    def test_one_saved_report_does_not_mask_missing_peer(self):
        self.report()
        self.assertIn("1/2", guard.check(self.path, self.rid))

    def test_all_saved_without_delivery_still_alert(self):
        self.report(0)
        self.report(1)
        self.assertIn("2/2", guard.check(self.path, self.rid))
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_stale_marker_rejected(self):
        self.report(marker="previous-run")
        self.assertIn("0/2", guard.check(self.path, self.rid))

    def test_partial_report_rejected(self):
        self.report().write_text(f"RUN {self.rid}\nSEAT evidence\nUnfinished")
        self.assertIn("0/2", guard.check(self.path, self.rid))

    def test_confirmed_failure_suppresses_duplicate(self):
        self.result()
        self.assertEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_other_run_receipt_rejected(self):
        self.result(run_id="other-run")
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_wrong_destination_rejected(self):
        envelope = self.envelope()
        envelope["response"]["receipt"]["threadId"] = "9"
        self.result(receipt=envelope)
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_unconfirmed_receipt_rejected(self):
        envelope = self.envelope()
        envelope["response"]["ok"] = False
        self.result(receipt=envelope)
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_malformed_receipt_rejected(self):
        self.result(receipt=[])
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_corrupt_and_missing_manifest_are_visible(self):
        self.path.write_text("{")
        self.assertIn("explicit failure", guard.check(self.path, self.rid))
        self.path.unlink()
        self.assertIn("explicit failure", guard.check(self.path, self.rid))

    def test_symlink_outside_run_not_counted(self):
        report = self.report()
        outside = self.root.parent / "outside.md"
        report.rename(outside)
        report.symlink_to(outside)
        self.assertIn("0/2", guard.check(self.path, self.rid))

    def test_old_receipt_time_rejected(self):
        envelope = self.envelope()
        envelope["sent_at"] = "2020-01-01T00:00:00+00:00"
        self.result(receipt=envelope)
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_other_run_envelope_rejected(self):
        envelope = self.envelope()
        envelope["run_id"] = "old-run"
        self.result(receipt=envelope)
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_wrong_message_rejected(self):
        self.result()
        (self.root / "final.md").write_text("Different report")
        self.assertNotEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_actual_tool_encoding_supported(self):
        envelope = self.envelope()
        envelope["sent_at"] = envelope["sent_at"].replace("+00:00", "Z")
        envelope["response"] = json.dumps(envelope["response"])
        self.result(receipt=envelope)
        self.assertEqual("NO_REPLY", guard.check(self.path, self.rid))

    def test_completed_receipt_cli_requires_reports(self):
        receipt = self.root / "send.json"
        guard.atomic(receipt, self.envelope())
        (self.root / "final.md").write_text("Explicit test outcome")
        command = [sys.executable, guard.__file__, "receipt", str(self.path), "--run-id", self.rid,
                   "--receipt-file", str(receipt), "--outcome", "complete"]
        self.assertNotEqual(0, subprocess.run(command, capture_output=True).returncode)
        self.report(0)
        self.report(1)
        (self.root / "final.md").write_text("Explicit test outcome")
        self.assertEqual(0, subprocess.run(command, capture_output=True).returncode)
        self.assertEqual("NO_REPLY", guard.check(self.path, self.rid))

if __name__ == "__main__":
    unittest.main()
