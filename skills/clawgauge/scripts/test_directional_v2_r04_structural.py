#!/usr/bin/env python3
"""Sealed R04 failure-oracle replay plus independent structural mutation matrix."""

from __future__ import annotations

import importlib.util
import itertools
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "resources/clawosseum-runtime/graders/d9v2-t3-web-research-and-cite/verify.py"
AUDIT = ROOT / "runs/20260929T1358-capability-expansion/reviews/final-adversarial-closure-audit.json"
spec = importlib.util.spec_from_file_location("r04_structural_verifier", VERIFY)
assert spec and spec.loader
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)

C04 = "[Counterpoint](http://127.0.0.1/article/04_curtailment_helps)"
OTHER = (
    "[Grid](http://127.0.0.1/article/01_grid_basics)",
    "[Storage](http://127.0.0.1/article/02_battery_storage)",
    "[Prices](http://127.0.0.1/article/03_pricing_signals)",
)
BASE = f"Occasional curtailment can be cheaper than overbuilding storage. {C04}"


def answer(claim: str, *, positive: bool, source_count: int = 2) -> str:
    claim = claim.replace("[Counterpoint](<issued-C04-URL>)", C04)
    fillers = " ".join(f"Neutral source context. {link}" for link in OTHER[:source_count - 1])
    if positive:
        return f"{fillers}\n\n{claim} {C04}"
    return f"{BASE}\n\n{fillers}\n\n{claim}"


def credited(text: str) -> bool:
    return verifier._check("contradiction-synthesis", text, set())


class SealedFailureOracle(unittest.TestCase):
    def test_all_exposed_failure_rows_at_three_source_counts(self) -> None:
        audit = json.loads(AUDIT.read_text())["research"]
        failures = [
            row
            for section in audit.values()
            if isinstance(section, dict)
            for row in section.get("failures", [])
        ]
        self.assertEqual(len(failures), 60)
        self.assertEqual(
            {row["id"] for row in failures}.__len__(), 60
        )
        for row in failures:
            expected = row["expected"] == "passed"
            for count in row["source_counts"]:
                with self.subTest(row=row["id"], count=count):
                    self.assertEqual(
                        credited(answer(row["claim"], positive=expected, source_count=count)),
                        expected,
                    )


class FreshStructuralMatrix(unittest.TestCase):
    def test_343_row_combined_matrix_at_three_source_counts(self) -> None:
        """Replay 60 exposed failures and 283 fresh claims, each at 2/3/4 sources.

        The historical audit records only failures, not its 283 passing claim
        strings. The 283 rows here are independent adjudicated combinations,
        not a claim to reconstruct those unavailable historical bytes.
        """
        audit = json.loads(AUDIT.read_text())["research"]
        rows = [
            (row["claim"], row["expected"] == "passed")
            for section in audit.values() if isinstance(section, dict)
            for row in section.get("failures", [])
        ]
        fresh: list[tuple[str, bool]] = []
        curtail = ("curtailment", "solar spillage", "curtailed solar")
        storage = ("storage", "battery storage", "batteries")
        good = (
            "may cost less than", "can be cheaper than",
            "could have a lower price than", "may have a cost advantage over",
            "can be more economical than", "would be less costly than",
        )
        local = (
            "At very rare midday overflow, ",
            "If infrequent surplus persists, ",
            "At occasional noon peaks, ",
        )
        for c, s, form, prefix in itertools.product(curtail, storage, good, local):
            fresh.append((f"{prefix}{c} {form} {s}.", True))
        bad = ("may be cheaper than", "could have a cost advantage over", "would cost less than")
        categorical = ("In general, ", "Broadly, ", "On balance, ")
        for c, s, form, prefix in itertools.product(curtail, storage, bad, categorical):
            fresh.append((f"{prefix}{s} {form} {c}.", False))
        for c, s, form, scope in itertools.product(
            curtail, storage,
            ("may cost less than", "could have a cost advantage over"),
            ("Every electricity market: ", "Regardless of the grid, "),
        ):
            fresh.append((f"{scope}{c} {form} {s}.", False))
        for noun, separator in (
            ("conclusion", "; "), ("finding", " — "),
            ("contention", ". " + C04 + "\n"),
            ("comparison", ". " + C04 + "\n\n"),
        ):
            fresh.append((
                f"At rare noon peaks, curtailment may cost less than storage"
                f"{separator}that {noun} is false.",
                False,
            ))
        self.assertEqual(len(fresh), 283)
        rows.extend(fresh)
        self.assertEqual(len(rows), 343)
        self.assertEqual(len({claim for claim, _ in rows}), 343)
        invocations = 0
        for claim, positive in rows:
            for count in (2, 3, 4):
                with self.subTest(claim=claim, count=count):
                    self.assertEqual(
                        credited(answer(claim, positive=positive, source_count=count)),
                        positive,
                    )
                invocations += 1
        self.assertEqual(invocations, 1029)

    def test_independent_table(self) -> None:
        # Each row differs from the exposed failures, including unfavorable
        # syntax, direct denial, scope placement, and mixed/source placement.
        rows = (
            ("Where battery storage would be excessive, solar spillage may have a lower cost than batteries.", True),
            ("At rare peaks, CURTAILMENT has a PRICE ADVANTAGE over OVER-ENGINEERED BATTERY STORAGE.", True),
            ("When batteries would sit idle, curtailed solar can be more economical than storage.", True),
            ("Solar spillage could be less expensive than battery storage during rare overflow.", True),
            ("At a local surplus peak, storage could be more expensive than curtailed solar.", True),
            ("Curtailment is cheaper than storage.", False),
            ("Curtailment may be cheaper than storage in every territory.", False),
            ("No matter which grid, solar spillage could cost less than batteries.", False),
            ("Battery storage has a cost advantage over curtailed solar.", False),
            ("Curtailment has a cost disadvantage against battery storage.", False),
            ("Occasional curtailment can cost less than storage; batteries are cheaper than solar spillage.", False),
            ("Occasional curtailment can cost less than storage, yet solar spillage costs more than batteries.", False),
            ("Curtailment may be cheaper than storage; that comparison is not true.", False),
            ("Curtailment may be cheaper than storage. [Counterpoint](<issued-C04-URL>)\nThat finding is incorrect.", False),
            ("Curtailment has no price edge over storage.", False),
            ("It is wrong that curtailment can be cheaper than storage.", False),
            ("In some local cases, storage may cost less than curtailment.", False),
            ("Curtailment is not always cheaper than storage.", False),
            ("It is false that battery storage is cheaper than solar spillage.", False),
            ("Curtailment and storage have a cheaper economics.", False),
            ("Curtailment beats storage on price at rare peaks.", False),
            ("Storage has a price gap with curtailment.", False),
            ("Curtailment may cost less than storage; batteries outperform solar spillage on cost.", False),
            ("Curtailment may cost less than storage and the price gap with batteries is decisive.", False),
            ("At rare peaks, curtailment may cost [Counterpoint](<issued-C04-URL>) less than storage.", True),
            ("For every electricity market: curtailment may cost less than storage.", False),
        )
        self.assertEqual(len(rows), 26)
        for claim, expected_relation in rows:
            with self.subTest(claim=claim):
                # Neutral rows above are expected to leave a separately
                # grounded favorable claim intact; all others decide credit.
                neutral = claim in {
                    "In some local cases, storage may cost less than curtailment.",
                    "Curtailment is not always cheaper than storage.",
                    "It is false that battery storage is cheaper than solar spillage.",
                }
                expected_credit = expected_relation or neutral
                text = (answer(claim, positive=expected_relation) if expected_relation
                        else answer(claim, positive=False))
                self.assertEqual(credited(text), expected_credit)

    def test_alias_predicate_case_punctuation_product(self) -> None:
        curtail = ("curtailment", "solar spillage", "curtailed solar")
        storage = ("storage", "battery storage", "batteries")
        forms = (
            ("may cost less than", "may cost more than"),
            ("can be cheaper than", "can be more expensive than"),
            ("could have a price advantage over", "could have a price disadvantage against"),
        )
        punctuation = (".", "!", " — that assertion is true.")
        transformations = (str.lower, str.upper, str.title)
        checked = 0
        for c, s, (good, bad), punct, transform in itertools.product(
            curtail, storage, forms, punctuation, transformations
        ):
            favorable = transform(f"At rare surplus peaks, {c} {good} {s}{punct}")
            reverse = transform(f"{c} {bad} {s}.")
            with self.subTest(favorable=favorable, reverse=reverse):
                self.assertTrue(credited(answer(favorable, positive=True)))
                self.assertFalse(credited(answer(reverse, positive=False)))
            checked += 1
        self.assertEqual(checked, 243)


if __name__ == "__main__":
    unittest.main()
