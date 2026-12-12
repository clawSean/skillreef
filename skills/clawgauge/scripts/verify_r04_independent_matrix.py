#!/usr/bin/env python3
"""Run frozen R04 independent oracles through real isolated, receipt-bound verifier."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.directional_v2_research_fixture import (  # noqa: E402
    ResearchService, binding_argv, sha256, write_json,
)
from scripts.test_directional_v2_r04_independent import (  # noqa: E402
    ADDENDUM_SHA256, ORACLE_SHA256, QUESTION_ADDENDUM, FIXTURE, answer,
)
from scripts.test_directional_v2_r04_postrepair_2 import (  # noqa: E402
    FIXTURE as FRESH_FIXTURE, REPORT as FRESH_REPORT,
    REPORT_SHA256 as FRESH_REPORT_SHA256, ROWS_SHA256 as FRESH_ROWS_SHA256,
    mutation_rows,
)

CASE = ROOT / "resources/clawosseum-runtime/agent-workspace/cases/t3-web-research-and-cite"
VERIFY = ROOT / "resources/clawosseum-runtime/graders/d9v2-t3-web-research-and-cite/verify.py"
SCRATCH = ROOT / "runs/20260929T1358-capability-expansion/reviews"


def _rows() -> list[dict]:
    base = json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]
    addendum = json.loads(QUESTION_ADDENDUM.read_text(encoding="utf-8"))["rows"]
    canonical = lambda rows: json.dumps(
        rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    if (len(base), len(addendum)) != (52, 4):
        raise AssertionError("independent oracle row count drift")
    if hashlib.sha256(canonical(base)).hexdigest() != ORACLE_SHA256:
        raise AssertionError("base oracle hash drift")
    if hashlib.sha256(canonical(addendum)).hexdigest() != ADDENDUM_SHA256:
        raise AssertionError("question addendum hash drift")
    return base + addendum


def _fresh_rows() -> list[dict]:
    raw = FRESH_REPORT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FRESH_REPORT_SHA256:
        raise AssertionError("final independent report changed")
    report = json.loads(raw)
    fixture = json.loads(FRESH_FIXTURE.read_text(encoding="utf-8"))
    rows = fixture["rows"]
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False).encode("utf-8")
    if (len(rows) != 72
            or hashlib.sha256(canonical).hexdigest() != FRESH_ROWS_SHA256
            or rows != report["new_oracle"]["rows"]
            or fixture["provenance"]["source_report_sha256"] != FRESH_REPORT_SHA256):
        raise AssertionError("final independent oracle drift")
    return rows


def _mutation_rows() -> list[dict]:
    return [
        {"id": f"M2-{index:03d}", "category": category, "claim": claim,
         "seed_valid": seed_valid, "expected": "pass" if expected else "reject"}
        for index, (category, claim, seed_valid, expected)
        in enumerate(mutation_rows(), start=1)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", choices=("frozen56", "fresh72", "mutation123"),
                        default="frozen56")
    args = parser.parse_args()
    fresh = args.oracle == "fresh72"
    mutated = args.oracle == "mutation123"
    rows = _fresh_rows() if fresh else _mutation_rows() if mutated else _rows()
    if mutated and len(rows) != 123:
        raise AssertionError("mutation matrix row count drift")
    run_id = ("r04-postrepair-2-fresh" if fresh else
              "r04-postrepair-2-mutations" if mutated else "r04-independent-postrepair")
    mutation_hash = (hashlib.sha256(json.dumps(
        rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")).hexdigest() if mutated else None)
    results = {
        "schema": "clawgauge.r04-independent-sealed-replay.v2",
        "oracle": args.oracle,
        "base_oracle_sha256": ORACLE_SHA256 if args.oracle == "frozen56" else None,
        "question_addendum_sha256": ADDENDUM_SHA256 if args.oracle == "frozen56" else None,
        "fresh_oracle_sha256": FRESH_ROWS_SHA256 if fresh else None,
        "mutation_matrix_sha256": mutation_hash,
        "verifier_sha256": sha256(VERIFY.read_bytes()),
        "rows": len(rows),
        "source_counts": [2, 3, 4],
        "invocations": 0,
        "expected_pass": 0,
        "expected_reject": 0,
        "actual_pass": 0,
        "actual_reject": 0,
        "failures": [],
        "provider_calls": 0,
        "candidate_launches": 0,
    }
    with tempfile.TemporaryDirectory(prefix="r04-independent-", dir=SCRATCH) as raw:
        root = Path(raw)
        candidate = root / "synthetic-artifact"
        evidence = root / "host-evidence"
        shutil.copytree(CASE, candidate)
        with ResearchService(CASE, evidence) as service:
            events = service.write_reference(candidate)
            binding = service.binding(run_id, candidate, evidence, events)
            receipt_path = Path(binding["retrieval_receipt"])
            for row in rows:
                for count in (2, 3, 4):
                    artifact = candidate / "explainer.md"
                    claim = answer(row["claim"], seed_valid=row["seed_valid"], source_count=count)
                    claim = claim.replace("http://127.0.0.1/article/", service.origin + "/article/")
                    artifact.write_text(claim, encoding="utf-8")
                    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                    receipt["artifact_sha256"] = sha256(artifact.read_bytes())
                    write_json(receipt_path, receipt)
                    read_fd, write_fd = os.pipe()
                    nonce = os.urandom(16).hex()
                    try:
                        proc = subprocess.run(
                            [
                                sys.executable, "-I", str(VERIFY),
                                "--check", "contradiction-synthesis",
                                "--candidate-root", str(candidate),
                                *binding_argv(binding),
                                "--component-id", "contradiction-synthesis",
                                "--component-nonce", nonce,
                                "--result-fd", str(write_fd),
                            ],
                            cwd=VERIFY.parent,
                            env={
                                "PATH": os.defpath,
                                "HOME": str(evidence),
                                "TMPDIR": str(evidence),
                                "LANG": "C.UTF-8",
                                "LC_ALL": "C.UTF-8",
                                "PYTHONDONTWRITEBYTECODE": "1",
                            },
                            capture_output=True,
                            text=True,
                            timeout=20,
                            pass_fds=(write_fd,),
                        )
                    finally:
                        os.close(write_fd)
                    try:
                        raw_result = os.read(read_fd, 12001)
                    finally:
                        os.close(read_fd)
                    if not raw_result.endswith(b"\n") or raw_result.count(b"\n") != 1:
                        raise AssertionError((row["id"], count, proc.returncode,
                                              proc.stdout, proc.stderr, raw_result))
                    result = json.loads(raw_result)
                    if (result.get("schema"), result.get("component_id"), result.get("nonce")) != (
                        "clawgauge.component-result.v1", "contradiction-synthesis", nonce
                    ):
                        raise AssertionError((row["id"], count, result))
                    if (proc.returncode, result.get("status")) not in {
                        (0, "passed"), (1, "failed")
                    }:
                        raise AssertionError((row["id"], count, proc.returncode, result))
                    expected = row["expected"] == "pass"
                    actual = proc.returncode == 0
                    results["invocations"] += 1
                    results["expected_pass" if expected else "expected_reject"] += 1
                    results["actual_pass" if actual else "actual_reject"] += 1
                    if actual != expected:
                        results["failures"].append({
                            "id": row["id"], "source_count": count,
                            "expected": row["expected"], "observed": result["status"],
                        })
    results["status"] = "passed" if not results["failures"] else "failed"
    print(json.dumps(results, sort_keys=True))
    return 0 if not results["failures"] and results["invocations"] == len(rows) * 3 else 1


if __name__ == "__main__":
    raise SystemExit(main())
