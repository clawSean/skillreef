#!/usr/bin/env python3
"""Replay the 343-row R04 matrix with issued loopback receipts and a private FD.

Only the 60 previously failing rows are stored verbatim in the historical
audit. The other 283 are independent fresh structural combinations from
test_directional_v2_r04_structural, not reconstructed historical bytes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import test_directional_v2_r04_structural as matrix  # noqa: E402
from scripts.directional_v2_research_fixture import (  # noqa: E402
    ResearchService, binding_argv, sha256, write_json,
)

CASE = ROOT / "resources/clawosseum-runtime/agent-workspace/cases/t3-web-research-and-cite"
VERIFY = ROOT / "resources/clawosseum-runtime/graders/d9v2-t3-web-research-and-cite/verify.py"


def main() -> int:
    results = {"invocations": 0, "passed_expected": 0, "failed_expected": 0}
    with tempfile.TemporaryDirectory(prefix="r04-sealed-matrix-") as raw:
        root = Path(raw)
        candidate = root / "candidate"
        evidence = root / "host-evidence"
        shutil.copytree(CASE, candidate)
        with ResearchService(CASE, evidence) as service:
            events = service.write_reference(candidate)
            binding = service.binding("r04-structural-matrix", candidate, evidence, events)
            receipt_path = Path(binding["retrieval_receipt"])

            def sealed(text: str) -> bool:
                text = text.replace("http://127.0.0.1/article/", service.origin + "/article/")
                artifact = candidate / "explainer.md"
                artifact.write_text(text, encoding="utf-8")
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
                            "PATH": os.defpath, "HOME": str(evidence), "TMPDIR": str(evidence),
                            "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                            "PYTHONDONTWRITEBYTECODE": "1",
                        },
                        capture_output=True, text=True, timeout=20,
                        pass_fds=(write_fd,),
                    )
                finally:
                    os.close(write_fd)
                try:
                    raw_result = os.read(read_fd, 12001)
                finally:
                    os.close(read_fd)
                if not raw_result.endswith(b"\n") or raw_result.count(b"\n") != 1:
                    raise AssertionError((proc.returncode, proc.stdout, proc.stderr, raw_result))
                result = json.loads(raw_result)
                if (result.get("schema"), result.get("component_id"), result.get("nonce")) != (
                    "clawgauge.component-result.v1", "contradiction-synthesis", nonce
                ):
                    raise AssertionError(result)
                if (proc.returncode, result.get("status")) not in {
                    (0, "passed"), (1, "failed")
                }:
                    raise AssertionError((proc.returncode, result))
                results["invocations"] += 1
                results["passed_expected" if proc.returncode == 0 else "failed_expected"] += 1
                return proc.returncode == 0

            test = matrix.FreshStructuralMatrix(
                "test_343_row_combined_matrix_at_three_source_counts"
            )
            with patch.object(matrix, "credited", side_effect=sealed):
                outcome = unittest.TestResult()
                test.run(outcome)
            if outcome.failures or outcome.errors:
                raise AssertionError({
                    "failures": outcome.failures[:3],
                    "errors": outcome.errors[:3],
                    "invocations": results["invocations"],
                })
    if results["invocations"] != 1029:
        raise AssertionError(results)
    print(json.dumps({"status": "passed", **results}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
