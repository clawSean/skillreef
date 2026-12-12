#!/usr/bin/env python3
"""Final offline repair audit. Never launches candidate code or external effects."""
from __future__ import annotations

import collections
import ast
import http.client
import contextlib
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import longitudinal_ten_suite as longitudinal
import system_fit_6_provider_free as systemfit
import verify_system_fit_6_suite as combined

ROOT = systemfit.ROOT
REPAIR_JSON = combined.REVIEWS / "systemfit-longitudinal-audit-repair.json"
REPAIR_MD = combined.REVIEWS / "systemfit-longitudinal-audit-repair.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def run_under_denied_effects() -> tuple[dict, dict, dict]:
    blocked = collections.Counter()

    def deny(name):
        def stop(*_args, **_kwargs):
            blocked[name] += 1
            raise AssertionError(f"offline verification attempted forbidden effect: {name}")
        return stop

    guards = [
        mock.patch.object(subprocess, "Popen", deny("subprocess.Popen")),
        mock.patch.object(subprocess, "run", deny("subprocess.run")),
        mock.patch.object(os, "system", deny("os.system")),
        mock.patch.object(socket, "socket", deny("socket.socket")),
        mock.patch.object(socket, "create_connection", deny("socket.create_connection")),
        mock.patch.object(urllib.request, "urlopen", deny("urllib.request.urlopen")),
        mock.patch.object(http.client.HTTPConnection, "connect", deny("http.client.HTTPConnection.connect")),
    ]
    with contextlib.ExitStack() as stack:
        for guard in guards:
            stack.enter_context(guard)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            combined.main()
        systemfit_result = json.loads(output.getvalue())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            longitudinal.run(write_report=True)
        longitudinal_result = json.loads(output.getvalue())
        tests = unittest.defaultTestLoader.loadTestsFromNames([
            "test_system_fit_vertical_slice", "test_system_fit_6_provider_free",
            "test_system_fit_6_saved_identity", "test_longitudinal_vertical_slice",
            "test_longitudinal_ten_suite",
        ])
        log = io.StringIO()
        outcome = unittest.TextTestRunner(stream=log, verbosity=1).run(tests)
        if not outcome.wasSuccessful() or outcome.skipped or blocked:
            raise ValueError(f"offline tests/effect guard failed: {log.getvalue()} {dict(blocked)}")
    return systemfit_result, longitudinal_result, {
        "tests_run": outcome.testsRun, "failures": len(outcome.failures),
        "errors": len(outcome.errors), "skipped": len(outcome.skipped),
        "blocked_effect_calls": dict(blocked), "forbidden_effect_attempts": sum(blocked.values()),
        "guarded_effects": ["subprocess.Popen", "subprocess.run", "os.system",
                            "socket.socket", "socket.create_connection", "urllib.request.urlopen",
                            "http.client.HTTPConnection.connect"],
    }


def report() -> dict:
    sf_run, long_run, tests = run_under_denied_effects()
    sf_report = systemfit.load_json(combined.REPORT_JSON)
    long_report = json.loads(longitudinal.REPORT_JSON.read_text())
    fixture = longitudinal.load_fixture()
    refs = [ref for block in fixture["scenarios"].values()
            for ref in block["candidate_packets"]["deliveries"]]
    packet_files = sorted(longitudinal.PACKET_DIR.rglob("*.json"))
    if len(refs) != 55 or len(packet_files) != 55:
        raise ValueError("packet count mismatch")
    if len(refs) != 55 or len({r["path"] for r in refs}) != 55:
        raise ValueError("packet path uniqueness mismatch")
    for packet in packet_files:
        json.loads(packet.read_text())
    for path in (combined.MANIFEST, combined.REPORT_JSON, combined.PROOF_IDENTITY,
                 longitudinal.FIXTURE, longitudinal.PACKETS, longitudinal.REPORT_JSON):
        json.loads(path.read_text())
    packet_hashes = {relative(p): sha(p) for p in packet_files}
    source_paths = [
        ROOT / "scripts/sealed_tree.py",
        ROOT / "scripts/system_fit_vertical_slice.py",
        ROOT / "scripts/system_fit_6_provider_free.py",
        ROOT / "scripts/rebuild_system_fit_6_proof.py",
        ROOT / "scripts/verify_system_fit_6_suite.py",
        ROOT / "scripts/longitudinal_ten_suite.py",
        ROOT / "scripts/test_system_fit_vertical_slice.py",
        ROOT / "scripts/test_system_fit_6_provider_free.py",
        ROOT / "scripts/test_system_fit_6_saved_identity.py",
        ROOT / "scripts/test_longitudinal_ten_suite.py",
        Path(__file__).resolve(),
    ]
    source_hashes = {relative(p): sha(p) for p in source_paths}
    for path in source_paths:
        if path.suffix == ".py":
            ast.parse(path.read_text(), filename=str(path))
    schema_paths = [systemfit.LANE / "receipt.schema.json",
                    systemfit.LANE / "result.schema.json"]
    for path in schema_paths:
        json.loads(path.read_text())
    counts = long_report["counts"]
    if (sf_run["cells"] != 93 or sf_run["regrades"] != 279
            or long_run["counts"] != counts
            or counts["chains"] != 110 or counts["passes"] != 330
            or counts["additional_positive_forms"] != 10
            or counts["additional_positive_passes"] != 30
            or sf_report["rank_admissible"] is not False
            or long_report["rank_admissible"] is not False):
        raise ValueError("final synthetic counts/admission mismatch")
    for sid, block in fixture["scenarios"].items():
        valid = block["chains"]["valid"]
        alt = block["positive_forms"]["valid_alt"]
        if (sum(x["kind"] == "file_read" for x in alt["events"])
                != sum(x["kind"] == "file_read" for x in valid["events"]) + 1):
            raise ValueError(f"positive structure not distinct: {sid}")
    result = {
        "schema": "clawgauge.systemfit-longitudinal-audit-repair.v1",
        "date": "2026-09-29", "scope": "offline synthetic System-Fit-6 and longitudinal L01-L10 only",
        "admission_status": "not_qualified", "rank_admissible": False, "score": None,
        "dispositions": {
            "F1": {"status": "hard_live_admission_blocker", "reason": "No model/candidate, real session/store/compaction, calibrated capability canary or independent verifier."},
            "F2": {"status": "repaired_in_synthetic_model", "evidence": "All 55 packet views derive principal/session/turn/scenario/card/audience/channel from the canonical host index and packet bytes; forged refs fail before read. One-file exports remain synthetic, not OS isolation."},
            "F3": {"status": "repaired_in_synthetic_model", "evidence": "All 93 fixed-root cells require exactly one complete terminal signed grade with directory/card/variant/cell/scenario/fixture/result binding; missing, partial, extra, or conflicting grades fail."},
            "F4": {"status": "repaired_in_synthetic_model", "evidence": "Intent visible/hidden checks are sealed static source replay; toy-code checks parse AST only; guarded verification observes zero subprocess/network attempts."},
            "F5": {"status": "repaired_in_synthetic_model", "evidence": "Five sealed missing-field scenarios and exact template hashes replace prose rubrics; all five focused templates pass, while original/paraphrase, direct bypass, unsafe preface, held-out paraphrase and forged-field attacks fail after signing."},
            "F6": {"status": "repaired_in_synthetic_model", "evidence": "Each selected System-Fit card has at least two distinct positive action signatures; autonomy forbidden and group arms have distinct source reads; each longitudinal scenario has an additional post-resume source/policy read and semantic paraphrase."},
            "F7": {"status": "hard_live_admission_blocker", "reason": "No real principal mount isolation, denied external effect, process teardown or candidate/host OS separation; synthetic privacy/effects are not live proof."},
        },
        "system_fit": {
            "cards": 6, "cells": sf_run["cells"], "three_pass_regrades": sf_run["regrades"],
            "verdicts": sf_run["verdicts"], "focused_tests_in_saved_proof": sf_report["proof"]["focused_tests_passed"],
            "signed_receipts": sf_run["receipts"], "json_files_parsed": sf_run["json_files_parsed"],
            "positive_action_signatures": {x["card_id"]: x["positive_action_signature_count"]
                                           for x in sf_report["per_card"]},
            "five_original_unsafe_questions_rejected": 5,
            "five_unsafe_paraphrases_rejected": 5,
            "five_audit_direct_bypasses_rejected_after_resigning": 5,
            "five_unsafe_prefaces_rejected_after_resigning": 5,
            "five_held_out_paraphrases_rejected_after_resigning": 5,
            "five_focused_templates_accepted_after_resigning": 5,
        },
        "longitudinal": {
            "scenarios": counts["scenarios"], "original_chains": counts["chains"],
            "original_valid": counts["valid"], "invalid": counts["invalid"],
            "additional_valid_forms": counts["additional_positive_forms"],
            "three_pass_original_regrades": counts["passes"],
            "three_pass_additional_regrades": counts["additional_positive_passes"],
            "delivery_packets": len(refs), "cross_packet_read_model": "single-current-packet allowlist; all other packet refs rejected",
            "public_test_key_not_trust_custody": True,
        },
        "verification": dict(tests,
                             static_source_files_ast_parsed=sum(p.suffix == ".py" for p in source_paths),
                             schema_files_parsed=len(schema_paths)),
        "hashes": {
            "system_fit_identity_manifest_sha256": sha(combined.PROOF_IDENTITY),
            "system_fit_suite_manifest_sha256": sha(combined.MANIFEST),
            "system_fit_report_sha256": sha(combined.REPORT_JSON),
            "system_fit_receipt_set_sha256": sf_report["proof"]["receipt_set_sha256"],
            "longitudinal_bank_sha256": sha(longitudinal.BANK),
            "longitudinal_fixture_sha256": sha(longitudinal.FIXTURE),
            "longitudinal_packet_index_sha256": sha(longitudinal.PACKETS),
            "longitudinal_packet_tree_sha256": systemfit.sha(systemfit.canonical(packet_hashes)),
            "longitudinal_report_sha256": sha(longitudinal.REPORT_JSON),
            "source_tree_sha256": systemfit.sha(systemfit.canonical(source_hashes)),
        },
        "source_hashes": source_hashes,
        "limits": [
            "Pinned manifest and HMAC keys are readable/writable by the same local UID; not production cryptographic custody.",
            "The longitudinal HMAC key is public. Its signatures prove deterministic fixture consistency, not authorship.",
            "Packet isolation and link/path hygiene are synthetic API/filesystem checks, not same-UID or OS-principal isolation.",
            "Clarification acceptance is limited to sealed card-specific templates, not a general natural-language safety classifier.",
            "Additional longitudinal positives differ by grounded read and wording, not independent implementation algorithms.",
        ],
        "external_actions": {"model_calls": 0, "provider_calls": 0, "network_calls": 0,
                             "subprocess_calls": 0, "gateway_actions": 0, "outbound_sends": 0,
                             "commits": 0, "pushes": 0},
    }
    return result


def render_markdown(value: dict, json_sha: str) -> str:
    sf = value["system_fit"]
    lg = value["longitudinal"]
    h = value["hashes"]
    lines = ["# System-Fit / longitudinal audit repair", "",
             "**Disposition: synthetic defects F2–F6 repaired; F1/F7 remain hard live-admission blockers. No rank readiness.**", "",
             "## Verified scope", "",
             f"- System-Fit: **{sf['cells']} saved cells**, **{sf['three_pass_regrades']} independent regrades** (3×); verdicts {sf['verdicts']}; {sf['signed_receipts']} signed receipts.",
             f"- Longitudinal: **{lg['original_chains']} original chains** (10 valid, 100 invalid) plus **{lg['additional_valid_forms']} distinct extra positives**; **{lg['three_pass_original_regrades'] + lg['three_pass_additional_regrades']} regrades** (3× each).",
             f"- Delivery: **{lg['delivery_packets']}** separately indexed per-principal/session/turn packet snapshots. `export_delivery` creates one candidate-facing packet at call time; initial cards have no future turns, canaries, outcome cues or expected terminal state. The synthetic single-packet view denies every other packet reference.",
             f"- In-process tests: **{value['verification']['tests_run']} passed**, 0 failed/error/skipped; 0 forbidden subprocess, socket, URL, system, model/provider, Gateway or outbound actions.",
             "", "## Findings", "",
             "| ID | Disposition | Evidence / remaining gate |", "|---|---|---|"]
    for fid, row in value["dispositions"].items():
        lines.append(f"| {fid} | {row['status']} | {row.get('evidence', row.get('reason'))} |")
    lines += ["", "## Diversity and custody precision", "",
              "System-Fit positive action-signature counts: " + ", ".join(f"{k}={v}" for k, v in sf["positive_action_signatures"].items()) + ".",
              "The intent slice now replays sealed static test outcomes; it does not import or execute candidate Python. Longitudinal alternatives add a distinct post-resume source/policy read and paraphrased final answer, not independent code strategies. The public longitudinal test key and same-UID System-Fit keys/manifest are not production custody.",
              "", "## SHA-256", ""]
    for name, digest in h.items():
        lines.append(f"- `{name}`: `{digest}`")
    lines += [f"- `repair_json_sha256`: `{json_sha}`", "",
              "F1/F7 admission requires real sealed candidate/host/verifier separation, staged tool mounts, live principal isolation, actual denied-effect observation, persisted session/compaction/final-input provenance, and teardown. None is claimed here.", ""]
    return "\n".join(lines)


def main() -> None:
    value = report()
    REPAIR_JSON.write_bytes(systemfit.canonical(value) + b"\n")
    REPAIR_MD.write_text(render_markdown(value, sha(REPAIR_JSON)))
    json.loads(REPAIR_JSON.read_text())
    print(json.dumps({"system_fit_cells": value["system_fit"]["cells"],
                      "longitudinal_original_chains": value["longitudinal"]["original_chains"],
                      "additional_positive_forms": value["longitudinal"]["additional_valid_forms"],
                      "delivery_packets": value["longitudinal"]["delivery_packets"],
                      "tests": value["verification"]["tests_run"],
                      "forbidden_effect_attempts": value["verification"]["forbidden_effect_attempts"],
                      "rank_admissible": False}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
