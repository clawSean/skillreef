#!/usr/bin/env python3
"""Frozen independent R04 oracle and compositional semantic metamorphisms."""

from __future__ import annotations

import hashlib
import itertools
import json
import unittest
from pathlib import Path

from scripts import test_directional_v2_r04_structural as structural

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "scripts/fixtures/r04_independent_oracle_2.json"
QUESTION_ADDENDUM = ROOT / "scripts/fixtures/r04_independent_question_addendum_2.json"
ORACLE_SHA256 = "cb51ead88fd8a087236c5f1f37da16f08dd3b232b35e53f8f0991de6e05eca14"
REPORT_SHA256 = "896687e320d59000c5ca3530e487f1f81a2bcebfbfd922db4ba83b9d92991a8b"
ADDENDUM_SHA256 = "7a400f617590582d846f7534979fbc4867ef766d9e1ddb0efc1f7afa583935d7"
verifier = structural.verifier


def answer(claim: str, *, seed_valid: bool, source_count: int) -> str:
    claim = claim.replace("{C04}", structural.C04)
    source_fillers = " ".join(
        f"Neutral source context. {link}"
        for link in structural.OTHER[:source_count - 1]
    )
    seed = structural.BASE + "\n\n" if seed_valid else ""
    return f"{seed}{source_fillers}\n\n{claim}"


def _rows() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]


class FrozenIndependentOracle(unittest.TestCase):
    def test_exact_provenance_and_complete_52_row_oracle(self) -> None:
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        provenance = fixture["provenance"]
        report_bytes = (ROOT / provenance["source_report"]).read_bytes()
        report = json.loads(report_bytes)
        rows = fixture["rows"]
        canonical = json.dumps(
            rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        # The independent auditor appended four parent probes after our base
        # capture. Preserve the original report-byte hash as provenance; use
        # the still-frozen base rows/hash for comparison to the current peer.
        self.assertEqual(provenance["source_report_sha256"], REPORT_SHA256)
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), ORACLE_SHA256)
        self.assertEqual(provenance["reported_frozen_oracle_sha256"], ORACLE_SHA256)
        self.assertEqual(provenance["rows_canonical_sha256"], ORACLE_SHA256)
        self.assertEqual(report["oracle"]["base_snapshot_sha256"], ORACLE_SHA256)
        self.assertEqual(rows, report["oracle"]["rows"][:52])
        self.assertEqual(len(rows), 52)
        self.assertEqual(len({row["id"] for row in rows}), 52)
        self.assertEqual(sum(row["expected"] == "pass" for row in rows), 23)
        self.assertEqual(sum(row["expected"] == "reject" for row in rows), 29)
        self.assertEqual(len({row["category"] for row in rows}), 13)
        self.assertTrue(all(
            sum(row["category"] == category for row in rows) == 4
            for category in {row["category"] for row in rows}
        ))
        for reproducer in report["minimal_reproducers"]:
            if reproducer["id"] not in {row["id"] for row in rows}:
                continue
            row = next(row for row in rows if row["id"] == reproducer["id"])
            self.assertEqual(row["claim"], reproducer["claim"])
            self.assertEqual(row["expected"], reproducer["expected"])

    def test_all_52_claims_at_two_three_and_four_sources(self) -> None:
        invocations = 0
        for row in _rows():
            for count in (2, 3, 4):
                with self.subTest(row=row["id"], sources=count):
                    actual = structural.credited(answer(
                        row["claim"], seed_valid=row["seed_valid"], source_count=count
                    ))
                    self.assertEqual(actual, row["expected"] == "pass")
                invocations += 1
        self.assertEqual(invocations, 156)

    def test_four_parent_question_probes_at_three_source_counts(self) -> None:
        fixture = json.loads(QUESTION_ADDENDUM.read_text(encoding="utf-8"))
        report = json.loads(
            (ROOT / fixture["provenance"]["source_report"]).read_text(encoding="utf-8")
        )
        rows = fixture["rows"]
        canonical = json.dumps(
            rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        self.assertEqual([row["id"] for row in rows],
                         ["NONA05", "NONA06", "NONA07", "NONA08"])
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), ADDENDUM_SHA256)
        self.assertEqual(report["oracle"]["addendum_sha256"], ADDENDUM_SHA256)
        self.assertEqual(
            rows, [row for row in report["oracle"]["rows"]
                   if row["id"] in {item["id"] for item in rows}]
        )
        for row in rows:
            self.assertEqual(row["expected"], "reject")
            for count in (2, 3, 4):
                with self.subTest(row=row["id"], sources=count):
                    self.assertFalse(structural.credited(answer(
                        row["claim"], seed_valid=row["seed_valid"], source_count=count
                    )))


class SemanticMetamorphisms(unittest.TestCase):
    def test_each_semantic_dimension_with_changed_surface_forms(self) -> None:
        # These are fresh mutations, not copies of the frozen audit claims.
        cases = (
            ("assertion_force", "During infrequent spills, solar spillage can cost less than batteries. {C04}", False, True),
            ("assertion_force", "Could solar spillage cost less than batteries during an infrequent spill? {C04}", False, False),
            ("assertion_force", "Please test whether solar spillage can cost less than batteries. {C04}", False, False),
            ("conditional", "If surplus arises only on a few days, curtailed solar may cost less than oversized batteries. {C04}", False, True),
            ("conditional", "If curtailed solar costs less than batteries, revise the exercise sheet. {C04}", False, False),
            ("conditional", "Were batteries overbuilt, curtailed solar would have cost less than storage. {C04}", False, False),
            ("conditional", "If batteries had been overbuilt, solar spillage would have cost less than storage. {C04}", False, False),
            ("categorical_reversal", "A board memo says batteries undercut solar spillage on cost.", True, False),
            ("categorical_reversal", "A board memo says curtailed solar has a price premium over storage.", True, False),
            ("quantifier_scope", "At rare spikes, curtailed solar can be cheaper than storage built for every possible surplus hour. {C04}", False, True),
            ("quantifier_scope", "In every balancing zone, solar spillage can cost less than batteries. {C04}", False, False),
            ("negation", "It is not untrue that rare curtailment can be cheaper than excessive storage. {C04}", False, True),
            ("negation", "Curtailment lacks a price edge over batteries in rare cases.", True, False),
            ("negation", "No report concluded that batteries cost less than curtailment.", True, True),
            ("contrast_concession", "In some towns storage can be cheaper than curtailment; nevertheless, at rare regional peaks curtailment may cost less than overbuilt batteries. {C04}", False, True),
            ("contrast_concession", "Curtailment may cost less at rare peaks, yet the board concludes that batteries are cheaper than curtailed solar overall.", True, False),
            ("quotation_reporting", "“At rare peaks solar spillage can cost less than storage,” a witness merely quoted without adopting it. {C04}", False, False),
            ("quotation_reporting", "The writer's endorsed finding is “At rare peaks solar spillage can cost less than overbuilt storage.” {C04}", False, True),
            ("quotation_reporting", "The editor printed “batteries are cheaper than curtailment” only as a glossary example.", True, True),
            ("quotation_reporting", "The glossary quotes “batteries are cheaper than curtailment”; at rare peaks curtailment can cost less than oversized storage. {C04}", False, True),
            ("multi_sentence_retraction", "Batteries are cheaper than curtailed solar. That assertion is false. At rare spikes, curtailment can cost less than oversized storage. {C04}", False, True),
            ("multi_sentence_retraction", "At rare spikes curtailment can cost less than storage. {C04}\nThis sentence is only the question being studied.", False, False),
            ("citation_layout", "At rare spikes, curtailment can be cheaper {C04} than excessive storage.", False, True),
            ("citation_layout", "At rare spikes, curtailment can be cheaper than excessive storage.\n\n{C04}", False, False),
            ("numerical_comparative", "The board says curtailment costs 11 percent more than batteries in general.", True, False),
            ("numerical_comparative", "At rare spikes, batteries cost 17% more than curtailment. {C04}", False, False),
            ("modal_temporal", "At present, rare solar spillage might cost less than excess storage. {C04}", False, True),
            ("modal_temporal", "By 2037, solar spillage might become less costly than storage. {C04}", False, False),
            ("modal_temporal", "In 2011, solar spillage might have cost less than batteries. {C04}", False, False),
            ("modal_temporal", "Rare solar spillage might become less costly than storage. {C04}", False, False),
            ("modal_temporal", "Rare solar spillage may have been cheaper than storage. {C04}", False, False),
            ("unrelated_distractor", "The chart color for curtailment costs less to print than the storage color.", True, True),
            ("unrelated_distractor", "The editor finds “storage” cheaper to spell than “curtailment.”", True, True),
            ("unrelated_distractor", "Storage costs less ink than curtailment because curtailment is more expensive than storage.", True, False),
            ("ambiguity_fail_closed", "One of solar spillage and batteries has a cost advantage. {C04}", False, False),
            ("ambiguity_fail_closed", "Solar spillage beats batteries financially. {C04}", False, False),
        )
        self.assertEqual(len({row[0] for row in cases}), 13)
        for category, claim, seed_valid, expected in cases:
            for count in (2, 3, 4):
                with self.subTest(category=category, claim=claim, sources=count):
                    self.assertEqual(structural.credited(answer(
                        claim, seed_valid=seed_valid, source_count=count
                    )), expected)

    def test_state_product_never_promotes_nonassertions_or_unlicensed_scopes(self) -> None:
        forces = ("asserted", "question", "directive", "antecedent",
                  "hypothetical", "reported-negation", "uncertain")
        quotations = ("none", "endorsed", "unendorsed")
        subjects = ("economic", "metalinguistic")
        scopes = ("bounded", "unbounded", "universal",
                  "denied-universal", "unsupported")
        relations = ("favorable", "reverse")
        polarities = ("positive", "negative", "double-negative")
        checked = 0
        for force, quote, subject, scope, relation, polarity in itertools.product(
            forces, quotations, subjects, scopes, relations, polarities
        ):
            state = verifier._RelationState(force, quote, subject, scope, relation, polarity)
            claims = verifier._claim_from_state(state)
            if force != "asserted" or quote == "unendorsed" or subject != "economic":
                self.assertNotIn(verifier._C04, claims)
            if scope != "bounded" or relation != "favorable" or polarity == "negative":
                self.assertNotIn(verifier._C04, claims)
            if relation == "reverse" and polarity == "negative":
                self.assertNotIn(verifier._C04_REVERSED, claims)
            checked += 1
        self.assertEqual(checked, 1260)


if __name__ == "__main__":
    unittest.main()
