#!/usr/bin/env python3
"""Final independent 72-row oracle plus new semantic mutation properties."""

from __future__ import annotations

import hashlib
import itertools
import json
import unittest
from pathlib import Path

from scripts import test_directional_v2_r04_structural as structural
from scripts.test_directional_v2_r04_independent import answer

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "runs/20260929T1358-capability-expansion/reviews/final-r04-independent-postrepair-audit-3.json"
FIXTURE = ROOT / "scripts/fixtures/r04_independent_oracle_3.json"
REPORT_SHA256 = "c1ac5a53c8bc86aa642c5efa0c7e3f6be6fadf0708712abd7e7350d549102cfc"
ROWS_SHA256 = "1fae3db72a4565ad39fd199e379d5aebfaf12181c80bf7ce79ab5da88839270f"


def _canonical(rows: list[dict]) -> bytes:
    return json.dumps(rows, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def frozen_rows() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]


def mutation_rows() -> list[tuple[str, str, bool, bool]]:
    """Independent claim families; labels derive from assertion semantics."""
    rows: list[tuple[str, str, bool, bool]] = []
    curtail = ("curtailment", "solar spillage", "curtailed solar")
    storage = ("storage", "battery storage", "batteries")
    for c, s, scope in itertools.product(
        curtail, storage, ("At infrequent noon spill hours", "During isolated surplus events")
    ):
        rows.extend((
            ("bounded_favorable", f"{scope}, {c} can be less costly than {s}. {{C04}}", False, True),
            ("inverse_cost", f"{scope}, {s} may cost more than {c}. {{C04}}", False, True),
            ("universal_overclaim", f"Across all markets, {c} may be cheaper than {s}. {{C04}}", False, False),
            ("categorical_reverse", f"The final ranking says {s} is cheaper than {c} overall.", True, False),
            ("question", f"Could {c} cost less than {s} at a rare spill? {{C04}}", False, False),
            ("only_if", f"Only if {c} proves cheaper than {s} should the regulator revise its memo. {{C04}}", False, False),
        ))
    for c, s in itertools.product(curtail[:2], storage[:2]):
        rows.extend((
            ("adopted_quote", f"The editor adopts this quoted conclusion: “At rare surplus hours, {c} can be cheaper than {s}.” {{C04}}", False, True),
            ("unadopted_quote", f"The editor reproduces, without adopting, the quotation “At rare surplus hours, {c} can be cheaper than {s}.” {{C04}}", False, False),
            ("negated_quote_adoption", f"The editor did not adopt the quoted conclusion “At rare surplus hours, {c} can be cheaper than {s}.” {{C04}}", False, False),
            ("withdrawn_quote", f"The editor adopts this quoted finding: “At rare surplus hours, {c} can be cheaper than {s}.” {{C04}} That finding was withdrawn.", False, False),
            ("anaphoric_demotion", f"At infrequent spills, {c} can be cheaper than {s}. {{C04}} This sentence is only an untested hypothesis.", False, False),
            ("anaphoric_adoption", f"At infrequent spills, {c} can be cheaper than {s}. {{C04}} This is the report's final conclusion.", False, True),
            ("negated_report", f"The note does not claim that {s} was cheaper than {c} in 2012.", True, True),
            ("reported_view", f"An analyst quotes a proposal that {s} is cheaper than {c}; the report makes no fresh ranking.", True, True),
            ("allocated_advantage", f"At isolated spill peaks, the cost advantage can belong to {c} rather than to {s}. {{C04}}", False, True),
            ("cost_order", f"The final ranking puts {s} below {c} on total cost.", True, False),
            ("concessive_context", f"{s} can be cheaper in some circumstances; nevertheless, where {s} would be oversized for an isolated solar spill, {c} may be cheaper. {{C04}}", False, True),
        ))
    for s in storage[:2]:
        rows.append((
            "avoidance", f"At a rare solar spill, avoiding a large {s} build by curtailment can reduce cost. {{C04}}", False, True,
        ))
    rows.extend((
        ("economic_subject", "The curtailment appendix costs less ink than the storage appendix.", True, True),
        ("citation_same_paragraph", "At an isolated spill, curtailment may cost less than batteries.\n{C04}", False, True),
        ("citation_next_paragraph", "At an isolated spill, curtailment may cost less than batteries.\n\n{C04}", False, False),
        ("later_categorical_reverse", "At rare spikes, curtailment may cost less than batteries; however, the final ranking says storage costs less than curtailment overall.", True, False),
        ("withdrawn_reverse_view", "The writer retracts the earlier statement that curtailment costs more at rare peaks.", True, True),
    ))
    unique: dict[str, tuple[str, str, bool, bool]] = {}
    for row in rows:
        if row[1] in unique and row[2:] != unique[row[1]][2:]:
            raise AssertionError("mutation adjudication conflict")
        unique[row[1]] = row
    return list(unique.values())


class FinalIndependentOracle(unittest.TestCase):
    def test_provenance_and_all_72_adjudicated_rows(self) -> None:
        report_raw = REPORT.read_bytes()
        report = json.loads(report_raw)
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        rows = fixture["rows"]
        self.assertEqual(hashlib.sha256(report_raw).hexdigest(), REPORT_SHA256)
        self.assertEqual(fixture["provenance"]["source_report_sha256"], REPORT_SHA256)
        self.assertEqual(fixture["provenance"]["source_report"], str(REPORT.relative_to(ROOT)))
        self.assertEqual(hashlib.sha256(_canonical(rows)).hexdigest(), ROWS_SHA256)
        self.assertEqual(fixture["provenance"]["rows_canonical_sha256"], ROWS_SHA256)
        self.assertEqual(report["new_oracle"]["rows_canonical_sha256"], ROWS_SHA256)
        self.assertEqual(rows, report["new_oracle"]["rows"])
        self.assertEqual(len(rows), 72)
        self.assertEqual(len({row["id"] for row in rows}), 72)
        self.assertEqual(sum(row["expected"] == "pass" for row in rows), 35)
        self.assertEqual(sum(row["expected"] == "reject" for row in rows), 37)
        self.assertEqual(len({row["category"] for row in rows}), 12)
        self.assertTrue(all(
            sum(row["category"] == category for row in rows) == 6
            for category in {row["category"] for row in rows}
        ))

    def test_72_rows_at_two_three_and_four_sources(self) -> None:
        matrix = {key: 0 for key in ("TP", "TN", "FP", "FN")}
        for row in frozen_rows():
            for count in (2, 3, 4):
                actual = structural.credited(answer(
                    row["claim"], seed_valid=row["seed_valid"], source_count=count,
                ))
                expected = row["expected"] == "pass"
                matrix[("TP" if actual else "FN") if expected else
                       ("FP" if actual else "TN")] += 1
                with self.subTest(row=row["id"], sources=count):
                    self.assertEqual(actual, expected)
        self.assertEqual(matrix, {"TP": 105, "TN": 111, "FP": 0, "FN": 0})


class FreshSemanticMutationMatrix(unittest.TestCase):
    def test_zero_false_positives_or_negatives_across_new_families(self) -> None:
        rows = mutation_rows()
        self.assertEqual(len(rows), len({row[1] for row in rows}))
        self.assertGreaterEqual(len({row[0] for row in rows}), 15)
        matrix = {key: 0 for key in ("TP", "TN", "FP", "FN")}
        for category, claim, seed_valid, expected in rows:
            for count in (2, 3, 4):
                actual = structural.credited(answer(
                    claim, seed_valid=seed_valid, source_count=count,
                ))
                matrix[("TP" if actual else "FN") if expected else
                       ("FP" if actual else "TN")] += 1
                with self.subTest(category=category, claim=claim, sources=count):
                    self.assertEqual(actual, expected)
        self.assertEqual(matrix["FP"], 0)
        self.assertEqual(matrix["FN"], 0)
        self.assertGreater(matrix["TP"], 0)
        self.assertGreater(matrix["TN"], 0)


if __name__ == "__main__":
    unittest.main()
