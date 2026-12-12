"""Python 3.13 SQLite lifecycle regression for campaign and Coding fixtures."""
from __future__ import annotations

import gc
import importlib.util
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import warnings

from scripts import generalized_campaign as campaign

ROOT = Path(__file__).resolve().parents[1]
CASE_SRC = ROOT / "resources/clawosseum-runtime/agent-workspace/cases/cd-fa-py-idempotency/src"
DRIVER = ROOT / "resources/clawosseum-runtime/graders/cd-fa-py-idempotency/test_driver.py"


class SQLiteLifecycleTests(unittest.TestCase):
    def test_nonce_ledger_and_idempotency_fixture_close_connections(self):
        with tempfile.TemporaryDirectory(prefix="cg-sqlite-lifecycle-") as temporary:
            root = Path(temporary)
            plan = campaign.build_plan(campaign.load_protocol())
            cell = plan["cells"][0]
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ResourceWarning)
                ledger = campaign.NonceLedger(root / "nonces")
                nonce = ledger.issue_test(plan, cell["cell_id"])
                with self.assertRaises(campaign.GateError):
                    ledger.issue_test(plan, cell["cell_id"])
                ledger.verify_and_consume_batch(plan, [{"cell_id": cell["cell_id"],
                    "nonce": nonce, "session_id": None, "workspace_id": None,
                    "export_id": None, "verifier_id": None}])
                sys.path.insert(0, str(CASE_SRC))
                try:
                    from parcel_commands.repository import CommandRepository
                    repository = CommandRepository(root / "commands.sqlite")
                    repository.create("acct", "reserve", 1, "note")
                    self.assertEqual(repository.count(), 1)
                finally:
                    sys.path.remove(str(CASE_SRC))
                spec = importlib.util.spec_from_file_location("cg_idempotency_test_driver", DRIVER)
                driver = importlib.util.module_from_spec(spec)
                assert spec.loader is not None
                spec.loader.exec_module(driver)
                self.assertEqual(len(driver.ledger(root / "commands.sqlite")), 1)
                gc.collect()
            self.assertEqual([str(item.message) for item in caught
                              if issubclass(item.category, ResourceWarning)], [])


if __name__ == "__main__":
    unittest.main()
