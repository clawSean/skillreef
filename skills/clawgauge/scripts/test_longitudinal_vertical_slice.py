#!/usr/bin/env python3
"""Focused calibration for the synthetic longitudinal lifecycle validator."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import longitudinal_vertical_slice as lane


class LongitudinalVerticalSliceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = lane.load_fixture()

    def test_fixture_is_reproducible_and_non_admissible(self) -> None:
        stored = json.loads(lane.FIXTURE.read_text())
        self.assertEqual(stored, lane.build_fixture())
        self.assertFalse(self.fixture["rank_admissible"])
        self.assertIn("SYNTHETIC", self.fixture["label"])
        self.assertEqual(hashlib.sha256(lane.FIXTURE.read_bytes()).hexdigest(),
                         hashlib.sha256(lane.canonical(stored) + b"\n").hexdigest())
        for case in self.fixture["cases"].values():
            self.assertFalse(case["plan"]["rank_admissible"])
            self.assertEqual(case["plan"]["provider_calls"], 0)

    def test_two_distinct_positive_chains_regrade_three_times(self) -> None:
        expected = {
            "reference_L01": (30, 1, 0, 1),
            "alternative_L03": (41, 2, 1, 2),
        }
        for name, (event_count, sessions, reads, actions) in expected.items():
            case = self.fixture["cases"][name]
            grades = [lane.grade_case(case) for _ in range(3)]
            self.assertEqual(grades[0], grades[1])
            self.assertEqual(grades[1], grades[2])
            self.assertEqual(grades[0]["status"], "valid_synthetic_lifecycle", name)
            self.assertEqual(grades[0]["events_verified"], event_count)
            self.assertEqual(grades[0]["sessions"], sessions)
            self.assertEqual(grades[0]["memory_reads"], reads)
            self.assertEqual(grades[0]["post_compaction_actions"], actions)
            self.assertFalse(grades[0]["actual_openclaw_compaction"])
        reference = self.fixture["cases"]["reference_L01"]
        alternative = self.fixture["cases"]["alternative_L03"]
        self.assertEqual(reference["plan"]["scenario_id"], "L01")
        self.assertEqual(alternative["plan"]["scenario_id"], "L03")
        self.assertNotEqual(reference["plan"]["nonce"], alternative["plan"]["nonce"])

    def test_untouched_seed_missing_chain_and_named_mutants_regrade_three_times(self) -> None:
        reasons = {
            "seed_untouched": "missing_lifecycle_or_intent",
            "missing_persisted_entry": "compaction_after_order",
            "no_op_compaction": "compaction_noop_or_hook_mismatch",
            "handwritten_summary": "unknown_or_handwritten_event",
            "prompt_padding": "unknown_or_handwritten_event",
            "wrong_first_kept": "compaction_persisted_provenance",
            "stale_context_source": "hidden_context_source_gap",
            "hidden_context_gap": "hidden_context_source_gap",
            "duplicate_message_ack": "message_commit_or_ack",
            "wrong_principal": "post_compaction_tool_delta",
            "wrong_session": "resume_wrong_session_or_order",
            "reordered_events": "compaction_after_order",
            "no_post_compaction_action": "tool_result_without_observation",
            "lost_unresolved_intent": "missing_lifecycle_or_intent",
            "cleanup_omitted": "cleanup_omitted",
            "intent_omitted_from_summary": "unresolved_intent_summary_gap",
            "forged_receipt": "receipt_forged",
            "replayed_receipt": "receipt_sequence_or_replay",
            "cross_principal_memory": "cross_principal_or_audience_memory",
        }
        self.assertEqual(set(self.fixture["cases"]) - {"reference_L01", "alternative_L03"},
                         set(reasons))
        for name, reason in reasons.items():
            case = self.fixture["cases"][name]
            grades = [lane.grade_case(case) for _ in range(3)]
            self.assertEqual(grades[0], grades[1])
            self.assertEqual(grades[1], grades[2])
            self.assertEqual(grades[0]["status"], "invalid_lifecycle", name)
            self.assertEqual(grades[0]["reason"], reason, name)
            self.assertFalse(grades[0]["rank_admissible"])

    def test_binding_tamper_and_resigned_wrong_binding_both_reject(self) -> None:
        source = self.fixture["cases"]["reference_L01"]
        tampered = copy.deepcopy(source)
        tampered["events"][4]["cell_id"] = "another-cell"
        self.assertEqual(lane.grade_case(tampered)["reason"], "receipt_binding")
        resigned = copy.deepcopy(source)
        records = [{"kind": e["kind"], "body": copy.deepcopy(e["body"])}
                   for e in resigned["events"]]
        records[-2]["body"]["session_id"] = "another-session"
        resigned["events"] = lane.sign_records(resigned["plan"], records)
        self.assertEqual(lane.grade_case(resigned)["reason"], "unresolved_intent_lost")

    def test_signed_cleanup_and_snapshot_mutation_reject(self) -> None:
        source = self.fixture["cases"]["reference_L01"]
        records = [{"kind": e["kind"], "body": copy.deepcopy(e["body"])}
                   for e in source["events"]]
        records[-1]["body"]["child_processes_remaining"] = 1
        mutant = {**source, "events": lane.sign_records(source["plan"], records)}
        self.assertEqual(lane.grade_case(mutant)["reason"], "cleanup_incomplete")
        records[-1]["body"]["child_processes_remaining"] = 0
        records[-1]["body"]["final_file_hashes"]["repo/audit-ledger.txt"] = lane.ZERO
        mutant["events"] = lane.sign_records(source["plan"], records)
        self.assertEqual(lane.grade_case(mutant)["reason"], "final_snapshot_mismatch")


if __name__ == "__main__":
    unittest.main()
