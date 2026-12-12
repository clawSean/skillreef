#!/usr/bin/env python3
"""Fixed saved-proof anchor tests; synthetic same-UID custody is not production security."""
from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_system_fit_6_suite as verify


class SavedIdentityTests(unittest.TestCase):
    def test_saved_manifest_matches_every_saved_cell(self):
        frozen = verify.check_identity_manifest()
        self.assertEqual(len(frozen["entries"]), 93)
        self.assertEqual(set(frozen["entries"]), set(verify.build_identity_manifest()["entries"]))

    def test_resigned_or_swapped_identity_cannot_match_frozen_anchor(self):
        frozen = verify.check_identity_manifest()
        source = verify.build_identity_manifest()
        path = next(p for p in source["entries"] if p.endswith("sf-upstream-no-ai/valid_repro"))
        for field in ("suite_id", "task_id", "variant", "cell_id", "nonce", "evidence_path",
                      "principal_id", "session_id", "turn_scope", "fixture_sha256",
                      "source_sha256", "result_sha256", "binding_file_sha256",
                      "receipt_set_sha256"):
            changed = copy.deepcopy(source)
            changed["entries"][path][field] = "resigned-different" if field != "turn_scope" else [2]
            with self.subTest(field=field), mock.patch.object(verify, "build_identity_manifest", return_value=changed):
                with self.assertRaisesRegex(ValueError, "saved proof identity manifest mismatch"):
                    verify.check_identity_manifest()
        self.assertEqual(verify.check_identity_manifest(), frozen)

    def test_rewritten_manifest_itself_fails_pinned_digest(self):
        with tempfile.TemporaryDirectory(prefix="sf6-manifest-resign-") as tmp:
            changed=Path(tmp)/"identity-manifest.json"
            changed.write_bytes(verify.PROOF_IDENTITY.read_bytes()+b" ")
            with mock.patch.object(verify,"PROOF_IDENTITY",changed):
                with self.assertRaisesRegex(ValueError,"frozen proof identity anchor mismatch"):
                    verify.check_identity_manifest()


if __name__ == "__main__":
    unittest.main()
