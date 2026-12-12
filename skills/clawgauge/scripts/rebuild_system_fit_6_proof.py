#!/usr/bin/env python3
"""Rebuild the offline System-Fit-6 proof in a fresh canonical directory.

This imports static simulator/test modules in-process. No subprocess, network,
provider, Gateway, candidate Python execution, or external effect is used.
"""
from __future__ import annotations

import collections
import io
import json
import unittest

import system_fit_6_provider_free as new
import system_fit_vertical_slice as intent
import verify_system_fit_6_suite as verify


def run() -> dict:
    proof = verify.PROOF
    if proof.exists():
        raise ValueError(f"proof root must be absent: {proof}")
    proof.mkdir(parents=True)
    intent_results = {name: intent.run_case(name, proof / "intent" / name)
                      for name in intent.SCRIPTS}
    (proof / "intent-run.json").write_bytes(new.canonical({
        "evidence_root": str(proof / "intent"), "results": intent_results}) + b"\n")
    new_results = [new.simulate(card, variant, proof / "five-modules" / card / variant)
                   for card in new.CARDS_IN_LANE
                   for variant in new.load_json(new.CARDS / card / "host/variants.json")]
    counts = collections.Counter(x["synthetic_verdict"] for x in new_results)
    (proof / "five-modules-summary.json").write_bytes(new.canonical({
        "cases": len(new_results), "verdicts": dict(sorted(counts.items()))}) + b"\n")
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromNames([
        "test_system_fit_vertical_slice", "test_system_fit_6_provider_free"])
    result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
    log = stream.getvalue()
    (proof / "focused-tests.txt").write_text(log)
    if not result.wasSuccessful():
        raise ValueError(f"focused tests failed:\n{log}")
    identity = verify.build_identity_manifest()
    (proof / "identity-manifest.json").write_bytes(new.canonical(identity) + b"\n")
    # A deliberate new proof freeze must pin this file's SHA-256 in
    # verify_system_fit_6_suite.FROZEN_PROOF_IDENTITY_SHA256 before verification.
    return {"cells": len(intent_results) + len(new_results), "focused_tests": result.testsRun,
            "identity_entries": len(identity["entries"]), "new_card_verdicts": dict(sorted(counts.items()))}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
