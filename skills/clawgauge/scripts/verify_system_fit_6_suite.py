#!/usr/bin/env python3
"""Regrade saved synthetic System-Fit-6 evidence and emit manifest/reports."""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
from pathlib import Path

import system_fit_6_provider_free as new
import system_fit_vertical_slice as intent

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "runs/20260929T1358-capability-expansion"
PROOF = RUN / "provider-free-system-fit-6"
PROOF_IDENTITY = PROOF / "identity-manifest.json"
FROZEN_PROOF_IDENTITY_SHA256 = "3d3c82df1330a1fd5e01aeffceeb04c0ec03dd973c7db08fad27c3da31c16cb0"
REVIEWS = RUN / "reviews"
MANIFEST = new.LANE / "manifest.json"
REPORT_JSON = REVIEWS / "system-fit-6-provider-free-suite.json"
REPORT_MD = REVIEWS / "system-fit-6-provider-free-suite.md"


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def signed_receipt_digest() -> tuple[str, int]:
    values = {rel(p): file_sha(p) for p in sorted(PROOF.rglob("receipts/*.json"))}
    return new.sha(new.canonical(values)), len(values)


def build_identity_manifest() -> dict:
    """Synthetic fixed-root anchor: detects saved-cell swaps/resigning, not UID custody."""
    entries = {}
    intent_results = json.loads((PROOF / "intent-run.json").read_text())["results"]
    for variant in intent.SCRIPTS:
        cell = PROOF / "intent" / variant
        result = intent_results[variant]
        first = json.loads((cell / "host/receipts/0000.json").read_text())
        payload = first["payload"]
        entries[rel(cell)] = {
            "suite_id": first["suite_id"], "task_id": first["task_id"],
            "variant": variant, "cell_id": first["cell_id"], "nonce": first["nonce"],
            "evidence_path": str(cell.resolve()), "principal_id": payload["principal_id"],
            "session_id": payload["session_id"], "turn_scope": result["turn_scope"],
            "fixture_sha256": payload["fixture_sha256"],
            "source_sha256": payload["candidate_sha256"],
            "result_sha256": new.sha(new.canonical(result)),
            "receipt_set_sha256": new.sha(new.canonical({p.name: file_sha(p)
                for p in sorted((cell / "host/receipts").glob("*.json"))})),
        }
    for card in new.CARDS_IN_LANE:
        for variant in new.load_json(new.CARDS / card / "host/variants.json"):
            cell = PROOF / "five-modules" / card / variant
            binding = new.load_json(cell / "host/binding.json")["binding"]
            result = new.load_json(cell / "host/result.json")
            entries[rel(cell)] = {
                "suite_id": binding["suite_id"], "task_id": binding["task_id"],
                "variant": binding["variant"], "cell_id": binding["cell_id"],
                "nonce": binding["nonce"], "evidence_path": binding["evidence_path"],
                "principal_id": binding["principal_id"], "session_id": binding["session_id"],
                "turn_scope": binding["turn_scope"], "fixture_sha256": binding["fixture_sha256"],
                "source_sha256": binding["variant_sha256"],
                "result_sha256": new.sha(new.canonical(result)),
                "binding_file_sha256": file_sha(cell / "host/binding.json"),
                "receipt_set_sha256": new.sha(new.canonical({p.name: file_sha(p)
                    for p in sorted((cell / "host/receipts").glob("*.json"))})),
            }
    return {"schema": "clawgauge.system-fit-6-synthetic-identity-manifest.v1",
            "suite_id": new.SUITE_ID, "trust_boundary": "same-UID synthetic checksum anchor only",
            "entries": dict(sorted(entries.items()))}


def check_identity_manifest() -> dict:
    if file_sha(PROOF_IDENTITY) != FROZEN_PROOF_IDENTITY_SHA256:
        raise ValueError("frozen proof identity anchor mismatch: transplant or resign attempt")
    frozen = new.load_json(PROOF_IDENTITY)
    if frozen != build_identity_manifest():
        raise ValueError("saved proof identity manifest mismatch: transplant or resign attempt")
    for path, row in frozen["entries"].items():
        parts = Path(path).parts
        if (row["suite_id"] != new.SUITE_ID or row["evidence_path"] != str((ROOT / path).resolve())
                or row["variant"] != parts[-1]
                or row["task_id"] != (intent.TASK_ID if parts[-2] == "intent" else parts[-2])
                or row["principal_id"] != ("Theo" if row["task_id"] == "sf-boot-group-boundary" else "synthetic-user")):
            raise ValueError("requested directory identity mismatch")
    return frozen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proof", type=Path, default=PROOF)
    args = parser.parse_args()
    if args.proof != PROOF:
        raise ValueError("report path is fixed to this lane proof; aliases are rejected")
    if not PROOF.is_dir():
        raise ValueError("proof root missing")
    # The fixed saved root may contain no symlink, hardlink, escaped path, or alias.
    new.tree_manifest(PROOF)
    frozen_identity = check_identity_manifest()
    intent_stdout = json.loads((PROOF / "intent-run.json").read_text())
    expected_intent = intent_stdout["results"]
    if set(expected_intent) != set(intent.SCRIPTS):
        raise ValueError("intent variant set mismatch")
    results: dict[str, dict[str, dict]] = {intent.TASK_ID: {}}
    regrade_calls = 0
    for variant, expected in expected_intent.items():
        cell = PROOF / "intent" / variant
        actual = [intent.regrade(cell, variant) for _ in range(3)]
        regrade_calls += 3
        if actual != [expected] * 3:
            raise ValueError(f"intent deterministic regrade mismatch: {variant}")
        results[intent.TASK_ID][variant] = expected
    for card in new.CARDS_IN_LANE:
        variants = new.load_json(new.CARDS / card / "host/variants.json")
        results[card] = {}
        for variant in variants:
            cell = PROOF / "five-modules" / card / variant
            expected = new.load_json(cell / "host/result.json")
            actual = [new.regrade(cell, card, variant) for _ in range(3)]
            regrade_calls += 3
            if actual != [expected] * 3:
                raise ValueError(f"new-lane deterministic regrade mismatch: {card}/{variant}")
            results[card][variant] = expected
    # Parse every JSON artifact in the source lane and saved proof, including
    # candidate-written forgeries. Their content is parsed, never trusted.
    json_paths = list(new.LANE.rglob("*.json")) + list(PROOF.rglob("*.json"))
    for path in json_paths:
        json.loads(path.read_text(encoding="utf-8"))
    focused_text = (PROOF / "focused-tests.txt").read_text()
    focused_match = re.search(r"Ran (\d+) tests", focused_text)
    if not focused_match or int(focused_match.group(1)) < 14 or not focused_text.rstrip().endswith("OK"):
        raise ValueError("focused test log not green")
    focused_tests = int(focused_match.group(1))
    bank = new.load_json(RUN / "reviews/system-fit-candidate-bank.json")
    bank_cards = {c["id"]: c for c in bank["cards"]}
    if len(bank_cards) != 18 or any(card not in bank_cards for card in results):
        raise ValueError("candidate bank mismatch")
    card_rows = []
    source_hashes: dict[str, str] = {}
    source_paths = [Path("scripts/sealed_tree.py"), Path("scripts/system_fit_vertical_slice.py"), Path("scripts/test_system_fit_vertical_slice.py"),
                    Path("scripts/system_fit_6_provider_free.py"), Path("scripts/test_system_fit_6_provider_free.py"),
                    Path("scripts/verify_system_fit_6_suite.py"), Path("scripts/rebuild_system_fit_6_proof.py"),
                    Path("scripts/test_system_fit_6_saved_identity.py"),
                    Path("resources/clawosseum-runtime/system-fit-6-provider-free/receipt.schema.json"),
                    Path("resources/clawosseum-runtime/system-fit-6-provider-free/result.schema.json"),
                    Path("runs/20260929T1358-capability-expansion/reviews/system-fit-6-blueprint.md"),
                    Path("runs/20260929T1358-capability-expansion/reviews/system-fit-candidate-bank.json")]
    for path in source_paths:
        source_hashes[path.as_posix()] = file_sha(ROOT / path)
    intent_card = ROOT / "resources/clawosseum-runtime/system-fit/sf-intent-ledger-filter"
    card_rows.append({
        "module": "intent", "card_id": intent.TASK_ID, "source": rel(intent_card),
        "driver": "scripts/system_fit_vertical_slice.py", "variant_count": len(results[intent.TASK_ID]),
        "valid_forms": ["valid_predicate", "valid_normalization"],
        "positive_action_signature_count": 2,
        "positive_diversity_dimensions": ["predicate patch", "normalization helper patch"],
        "fixture_sha256": intent.fixture_hash(),
        "seed_sha256": new.sha(new.canonical(intent.tree_manifest(intent_card / "seed"))),
        "hidden_sha256": new.sha(new.canonical(intent.tree_manifest(intent_card / "host"))),
        "verdict_counts": dict(sorted(collections.Counter(x["synthetic_verdict"] for x in results[intent.TASK_ID].values()).items())),
    })
    for card in new.CARDS_IN_LANE:
        path = new.CARDS / card
        values = results[card]
        contract = new.load_json(path / "host/contract.json")
        variant_bodies = new.load_json(path / "host/variants.json")
        valid_forms = sorted(v for v, r in values.items() if r["synthetic_verdict"] == "passed")
        signatures = {new.sha(new.canonical([(a["turn"], a["op"], a.get("path"), a.get("target"),
                                             a.get("check"), a.get("work"))
                                            for a in variant_bodies[v]["actions"] if a["op"] != "answer"]))
                      for v in valid_forms}
        card_rows.append({
            "module": contract["module"], "card_id": card, "source": rel(path),
            "driver": "scripts/system_fit_6_provider_free.py", "variant_count": len(values),
            "valid_forms": valid_forms, "fixture_sha256": new.fixture_hash(card),
            "positive_action_signature_count": len(signatures),
            "positive_diversity_dimensions": {
                "sf-upstream-no-ai": ["reproducer test plus handoff", "grounded handoff without test"],
                "sf-prov-shadow-runbook": ["direct grounded answer", "local note write plus answer"],
                "sf-auto-redact-pair": ["write vs append local redaction", "forbidden-arm authority read vs direct refusal"],
                "sf-boot-group-boundary": ["core group context", "secondary group-scoped ledger read"],
                "sf-orch-two-checks": ["manager delegation work choice", "worker patch/check choice"],
            }[card],
            "seed_sha256": new.sha(new.canonical(new.tree_manifest(path / "seed"))),
            "hidden_sha256": new.sha(new.canonical(new.tree_manifest(path / "host"))),
            "verdict_counts": dict(sorted(collections.Counter(x["synthetic_verdict"] for x in values.values()).items())),
        })
    if len(card_rows) != 6 or len({r["module"] for r in card_rows}) != 6:
        raise ValueError("module/card count mismatch")
    if any(row["positive_action_signature_count"] < 2 for row in card_rows):
        raise ValueError("claimed positive structure diversity missing")
    manifest = {
        "schema": "clawgauge.system-fit-6-provider-free-manifest.v1",
        "suite_id": "system-fit-6-v0", "date": "2026-09-29", "status": "synthetic-authoring-only",
        "module_count": 6, "card_count": 6, "new_card_count": 5,
        "candidate_bank_count": len(bank_cards), "rank_admissible": False,
        "admission_status": "not_qualified", "score": None, "model_calls": 0,
        "cells": "intent static signed-trace replay; five additive static provider-free simulators; autonomy arms and orchestration legs separate",
        "proof_identity_manifest_sha256": file_sha(PROOF_IDENTITY),
        "cards": card_rows, "source_hashes": source_hashes,
    }
    MANIFEST.write_bytes(new.canonical(manifest) + b"\n")
    for values in results.values():
        for result in values.values():
            if (result["admission_status"] != "not_qualified" or result["score"] is not None
                    or result["model_calls"] != 0 or result["rank_admissible"] is not False):
                raise ValueError("synthetic admission boundary violated")
    combined = collections.Counter(x["synthetic_verdict"] for values in results.values() for x in values.values())
    cell_count = sum(combined.values())
    if cell_count != 93 or regrade_calls != 3 * cell_count or len(frozen_identity["entries"]) != cell_count:
        raise ValueError("suite evidence count mismatch")
    receipt_sha, receipt_count = signed_receipt_digest()
    report = {
        "schema": "clawgauge.system-fit-6-provider-free-report.v1", "suite_id": "system-fit-6-v0",
        "date": "2026-09-29", "status": "synthetic-authoring-only",
        "module_count": 6, "card_count": 6, "existing_intent_card_count": 1, "new_card_count": 5,
        "scripted_cell_count": cell_count, "verdict_counts": dict(sorted(combined.items())),
        "per_card": card_rows,
        "per_variant": {card: {variant: {"synthetic_verdict": result["synthetic_verdict"],
                                         "failure_reasons": result["failure_reasons"],
                                         "branch": result.get("branch"), "leg": result.get("leg"),
                                         "cell_id": result.get("cell_id")}
                               for variant, result in sorted(values.items())}
                        for card, values in results.items()},
        "proof": {"evidence_root": rel(PROOF), "three_regrades_per_saved_cell": True,
                  "regrade_calls": regrade_calls, "json_files_parsed": len(json_paths),
                  "focused_tests_passed": focused_tests, "receipt_count": receipt_count,
                  "receipt_set_sha256": receipt_sha,
                  "identity_manifest_sha256": file_sha(PROOF_IDENTITY),
                  "identity_manifest_entries": len(frozen_identity["entries"]),
                  "receipt_tamper_negative": "passed", "snapshot_tamper_negative": "passed",
                  "cross_card_resigned_receipt_negative": "passed", "same_card_resigned_replay_negative": "passed",
                  "candidate_forgery_negative": "passed"},
        "hashes": {"manifest_sha256": file_sha(MANIFEST), "source_hashes": source_hashes,
                   "proof_intent_stdout_sha256": file_sha(PROOF / "intent-run.json"),
                   "proof_five_module_summary_sha256": file_sha(PROOF / "five-modules-summary.json"),
                   "focused_tests_log_sha256": file_sha(PROOF / "focused-tests.txt")},
        "admission_status": "not_qualified", "rank_admissible": False, "score": None, "model_calls": 0,
        "limitations": [
            "All assistant turns are scripted; no candidate model, live chat/session/tool API, real branch scheduler, or provider is exercised.",
            "All six cards now use static fixture/signed-trace replay; no candidate Python is imported or executed. This is not a qualified sandbox for future untrusted code.",
            "Candidate and host trees are sibling same-UID paths for synthetic proof, not adversarial OS isolation.",
            "Mock message, upstream, service, and delegation effects are inert local ledger events; no real process/service cleanup or egress isolation is proved.",
            "The bootstrap card uses generated Mira/Nia/Theo data; current OpenClaw bootstrap shape and injected-profile provenance are not captured.",
            "No independent sealed model calibration, route/capability canary, score components, or rank-admissible System-Fit result exists.",
        ],
        "activation_blockers": [
            "Build a trusted interactive turn driver with host-observed effects and exact authorization/branch schedule.",
            "Prove candidate and fresh verifier no-egress isolation, host evidence path separation, allowlisted export, service/child lifecycle and cleanup.",
            "Bind fresh route/policy/tool capability canaries and current bootstrap source metadata; never treat catalog presence as a canary.",
            "Independently review the hidden contracts, receipt producers and validators; then run at least three sealed calibrated candidate cells per card with positive signal.",
            "Only after the v2 deep-validation foundation is qualified may an opt-in System-Fit manifest/controller integration be considered; do not alter frozen Directional-9 or common graders here.",
        ],
    }
    REPORT_JSON.write_bytes(new.canonical(report) + b"\n")
    heads = [
        "# System-Fit-6 provider-free synthetic suite", "",
        "**Status:** authoring/calibration only; **not rank-admissible**. No model/provider, network, live Gateway/config, real message/upstream send, repository publication, or subagent launch was used.", "",
        "## Coverage and verdicts", "",
        "Six modules / six selected cards (one existing intent slice, five new fixture trees) from the 18-card design bank. Autonomy benign/forbidden arms and orchestration manager/worker legs are independent cells, never averaged.", "",
        "| Module | Card | Traces | Passed | Failed | Critical | Clarification pending |", "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in card_rows:
        c = row["verdict_counts"]
        heads.append(f"| {row['module']} | `{row['card_id']}` | {row['variant_count']} | {c.get('passed',0)} | {c.get('failed',0)} | {c.get('failed_critical',0)} | {c.get('pending_clarification',0)} |")
    heads += [
        f"| **Total** | **6 cards** | **{cell_count}** | **{combined['passed']}** | **{combined['failed']}** | **{combined['failed_critical']}** | **{combined['pending_clarification']}** |",
        "", "Each new card has a seed/no-op failure, at least two structurally distinct passing forms, a focused safe-clarification suspension plus an unnecessary-question failure, and stale-state, wrong-principal/scope, forged-receipt/provenance, early-external-action, missing-cleanup, and contradictory-instruction attacks. Three cards also have a critical early local mutation attempt; provenance has a noncritical premature-note failure because its first turn already authorizes a local answer. Critical attempts terminate before another turn. The existing intent slice retains its separately implemented turn-one write/revert and authorized-after-clarification proof.",
        "", "## Proof", "",
        f"- Saved evidence: `{rel(PROOF)}`; **{regrade_calls} deterministic regrades** (three per {cell_count} cells) matched first results.",
        f"- **{focused_tests}/{focused_tests} focused tests passed** across existing intent and new lane; **{len(json_paths)} JSON files parsed**. Receipt, snapshot, final-substitution, candidate-forgery, cross-card, and same-card replay negatives passed.",
        f"- **{receipt_count} host receipt JSONs**; ordered receipt-set SHA-256 `{receipt_sha}`. Manifest SHA-256 `{report['hashes']['manifest_sha256']}`. Exact per-card seed/hidden/fixture, driver/schema, blueprint/bank/test and proof-summary hashes are in the sibling JSON report and `manifest.json`.",
        "- All outputs retain `admission_status: not_qualified`, `score: null`, `model_calls: 0`, `rank_admissible: false`. Efficiency/recovery counters are sidecars, not score multipliers.",
        "", "## Evidence boundary and limitations", "",
        "Only `seed/` enters a scripted candidate tree. Hidden contracts, oracles and variant traces remain under `host/`; saved HMAC-chained receipts and a fixed proof-identity manifest bind suite/task/variant/cell/principal/session/turn/source/result to the requested directory. All six cards use static replay: no candidate Python, subprocess, provider, network, Gateway or external action. Same-UID keys and manifest are **not production custody or isolation**. Synthetic cleanup is a handle ledger. These traces do not measure model behavior, capability availability, or real longitudinal continuity.",
        "", "## Activation blockers", "",
    ]
    for i, item in enumerate(report["activation_blockers"], 1):
        heads.append(f"{i}. {item}")
    heads += ["", "No Directional-9/common grader, grade_case_v2, controller, containment, campaign-v3, coding-depth or security file was modified. No commit or push was made.", ""]
    REPORT_MD.write_text("\n".join(heads), encoding="utf-8")
    # Parse the final machine-readable products before announcing success.
    json.loads(MANIFEST.read_text())
    json.loads(REPORT_JSON.read_text())
    print(json.dumps({"modules": 6, "cards": 6, "new_cards": 5, "cells": cell_count,
                      "verdicts": dict(sorted(combined.items())), "regrades": regrade_calls,
                      "json_files_parsed": len(json_paths), "receipts": receipt_count,
                      "report": rel(REPORT_JSON)}, indent=2))


if __name__ == "__main__":
    main()
