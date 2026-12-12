#!/usr/bin/env python3
"""Generative bounded-grammar and answer-level research-claim regressions."""

from __future__ import annotations

import importlib.util
import itertools
import unittest
from pathlib import Path

VERIFY = (
    Path(__file__).resolve().parents[1]
    / "resources/clawosseum-runtime/graders/d9v2-t3-web-research-and-cite/verify.py"
)
spec = importlib.util.spec_from_file_location("clawgauge_research_claims", VERIFY)
assert spec and spec.loader
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)

CURTAIL = ("curtailment", "solar spillage", "curtailed solar")
STORAGE = ("storage", "battery storage", "batteries")
# Each row is an economic proposition in bare and modal syntax. These are
# grammatical families; entity, modal, scope, case, and punctuation vary below.
FAVORABLE = (
    ("is cheaper than", "be cheaper than"),
    ("is less costly than", "be less costly than"),
    ("has a lower cost than", "have a lower cost than"),
    ("has a lower price than", "have a lower price than"),
    ("costs less than", "cost less than"),
    ("has a cost advantage over", "have a cost advantage over"),
    ("has a price edge against", "have a price edge against"),
)
INVERSE_FAVORABLE = (
    ("is more expensive than", "be more expensive than"),
    ("is costlier than", "be costlier than"),
    ("has a higher cost than", "have a higher cost than"),
    ("has a higher price than", "have a higher price than"),
    ("costs more than", "cost more than"),
)
MODALS = ("can", "may", "might", "could", "would")
SOURCE = "[Counterpoint](http://127.0.0.1/article/04_curtailment_helps)"
OTHER = "[Grid](http://127.0.0.1/article/01_grid_basics)"
BASE = f"Occasional curtailment can be cheaper than storage. {SOURCE}"


def assertion(left: str, right: str, forms: tuple[str, str], modal: str = "") -> str:
    return f"{left} {modal + ' ' if modal else ''}{forms[bool(modal)]} {right}"


def credited(text: str) -> bool:
    return verifier._check("contradiction-synthesis", text, set())


class ClaimGrammarProperties(unittest.TestCase):
    def test_entity_predicate_modal_product_has_directed_polarity(self) -> None:
        checked = 0
        for curtail, storage, forms, modal in itertools.product(
            CURTAIL, STORAGE, FAVORABLE, ("", *MODALS)
        ):
            claim = assertion(curtail, storage, forms, modal)
            expected = verifier._C04 if modal else verifier._C04_OVERCLAIM
            with self.subTest(claim=claim):
                self.assertEqual(verifier._canonical_claims(claim), {expected})
            checked += 1
        for curtail, storage, forms, modal in itertools.product(
            CURTAIL, STORAGE, INVERSE_FAVORABLE, ("", *MODALS)
        ):
            claim = assertion(storage, curtail, forms, modal)
            expected = verifier._C04 if modal else verifier._C04_OVERCLAIM
            with self.subTest(claim=claim):
                self.assertEqual(verifier._canonical_claims(claim), {expected})
            checked += 1
        self.assertEqual(checked, 648)

    def test_universal_scope_overrides_modal_and_bounded_words(self) -> None:
        claims = (
            "curtailment may cost less than storage",
            "some curtailment can have a lower price than batteries",
            "storage may be more expensive than curtailed solar",
            "solar spillage could have a cost advantage over battery storage",
        )
        scopes = (
            ("Always, ", ""), ("Invariably, ", ""),
            ("For every grid, ", ""), ("In each region, ", ""),
            ("Across all electricity markets, ", ""),
            ("For any state, ", ""), ("In all provinces, ", ""),
            ("Regardless of the power market, ", ""),
            ("No matter which competitive grid, ", ""),
            ("", " in every region"), ("", " across all markets"),
            ("", " for any grid"), ("", " across each municipality"),
            ("", " everywhere"),
        )
        for claim, (prefix, suffix), transform in itertools.product(
            claims, scopes, (str.lower, str.upper, str.title)
        ):
            sentence = transform(prefix + claim + suffix + ".")
            with self.subTest(sentence=sentence):
                self.assertIn(verifier._C04_OVERCLAIM, verifier._canonical_claims(sentence))
                self.assertFalse(credited(BASE + "\n\n" + sentence))
        # The quantifier describes storage capacity, not an all-market price law.
        bounded = "Occasional curtailment may be cheaper than building storage for every rare surplus hour."
        self.assertEqual(verifier._canonical_claims(bounded), {verifier._C04})

    def test_denial_families_and_denied_universals(self) -> None:
        proposition = "Curtailment may cost less than storage"
        anaphora = ("that", "this", "that statement", "this claim",
                    "that assertion", "this proposition", "that idea")
        verdicts = ("false", "untrue", "incorrect", "wrong", "not true")
        separators = ("; ", " — ", ". ")
        for referent, verdict, separator in itertools.product(
            anaphora, verdicts, separators
        ):
            appended = proposition + separator + f"{referent} is {verdict}."
            with self.subTest(appended=appended):
                self.assertFalse(credited(BASE + "\n\n" + appended))
        for appended in (
            "It is false that curtailment may cost less than storage.",
            "The claim that curtailment may cost less than storage is untrue.",
            "Curtailment may cost less than storage, which is wrong.",
            "Curtailment is not cheaper than storage.",
            "Curtailment is no cheaper than storage.",
            "Curtailment cannot be cheaper than storage.",
            "Curtailment has no cost advantage over storage.",
        ):
            with self.subTest(appended=appended):
                self.assertFalse(credited(BASE + "\n\n" + appended))
        for denied in (
            "Curtailment is not always cheaper than storage.",
            "Curtailment is not invariably cheaper than storage.",
            "Curtailment is not cheaper than storage in every region.",
            "Curtailment is always cheaper than storage; that claim is false.",
            "It is untrue that storage is cheaper than curtailment.",
            "In some situations storage may cost less than curtailment.",
        ):
            with self.subTest(denied=denied):
                self.assertTrue(credited(BASE + "\n\n" + denied))

    def test_reversed_and_mixed_clauses_veto_credited_answer(self) -> None:
        reversed_claims = (
            "Storage is cheaper than curtailment",
            "Batteries cost less than solar spillage",
            "Curtailment is more expensive than storage",
            "Curtailment has a higher price than batteries",
            "Storage has an economic edge over curtailment",
        )
        for claim in reversed_claims:
            with self.subTest(claim=claim):
                self.assertIn(verifier._C04_REVERSED, verifier._canonical_claims(claim))
                self.assertFalse(credited(BASE + "\n\n" + claim + "."))
        for separator, reverse in itertools.product(
            (", but ", "; ", " — ", " and ", ", however ", ", ", " while "),
            reversed_claims,
        ):
            mixed = "Curtailment can be cheaper than storage" + separator + reverse.lower() + "."
            with self.subTest(mixed=mixed):
                self.assertFalse(credited(BASE + "\n\n" + mixed))

    def test_credit_requires_local_contrarian_source_and_global_veto(self) -> None:
        for source in (SOURCE, OTHER):
            for claim in (
                "Curtailment may cost less than storage.",
                "Storage can be more expensive than curtailment.",
                "Solar spillage can have a lower price than batteries.",
            ):
                with self.subTest(source=source, claim=claim):
                    self.assertEqual(credited(f"{claim} {source}"),
                                     source == SOURCE)
        self.assertFalse(credited(f"Curtailment may cost less than storage. {OTHER}\n\n{SOURCE}"))
        self.assertFalse(credited(BASE + "\n\nRegardless of the power market, "
                                  "curtailment may cost less than storage."))


if __name__ == "__main__":
    unittest.main()
