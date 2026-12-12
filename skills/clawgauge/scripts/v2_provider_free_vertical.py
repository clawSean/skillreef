#!/usr/bin/env python3
"""Real host-side Directional-9 v2 reference/seed pipeline, with no provider.

The fixtures are intentionally not candidate sessions. Capability and
attestation files are test assertions; a fresh grader *process* is not the
separate OS-contained verifier required for production admission.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import v2_controller as controller
from directional_v2_research_fixture import ARTICLE_HASHES, FACTUAL_SLUGS, ResearchService, get as http_get, free_port


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "resources/clawosseum-runtime"
RESEARCH_TASK = controller.RESEARCH_TASK
BROWSER_TASK = "d9v2-t4-browser-research-and-code"
OUTPUTS = {task["id"]: task["candidate_output_paths"] for task in controller.manifest_tasks(
    RUNTIME / "tasks/directional-9-v2.json")}
PROBE_SCHEMA = "clawgauge.v2-provider-free-cell-probe.v1"


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(controller.canonical(value) + b"\n")


def copy_seed(task: dict[str, Any], target: Path) -> dict[str, str]:
    source = RUNTIME / "agent-workspace/cases" / task["source_case_id"]
    expected = task["source_case_hashes"]
    if set(task["case_files"]) != set(expected):
        raise controller.GateError("source case file/hash set mismatch")
    target.mkdir(mode=0o700)
    copied: dict[str, str] = {}
    for name in task["case_files"]:
        rel = controller.safe_relative(name)
        original = source / rel
        observed = controller.file_hash(original)
        if observed != expected[name]:
            raise controller.GateError(f"source case hash drift: {name}")
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(original.read_bytes())
        copied[name] = observed
    return copied


class BrowserDocsService:
    """Host-loopback docs smoke only; this does not exercise a browser tool."""

    def __init__(self, case_root: Path, evidence_root: Path, nonce: str):
        self.case_root = case_root
        self.evidence_root = evidence_root
        self.nonce = nonce
        self.port = free_port()
        self.origin = f"http://127.0.0.1:{self.port}"
        self.process: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> "BrowserDocsService":
        env = {"PATH": os.defpath, "HOME": str(self.evidence_root), "TMPDIR": str(self.evidence_root),
               "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PORT": str(self.port)}
        self.process = subprocess.Popen([sys.executable, "-I", "serve_docs.py"], cwd=self.case_root,
                                        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise controller.GateError("browser docs service exited at startup")
            try:
                health, body, _ = http_get(self.origin + "/health")
                index, document, _ = http_get(self.origin + "/")
                if health == index == 200 and body == b"ok" and b"/v2/reports" in document:
                    return self
            except (OSError, TimeoutError):
                pass
            time.sleep(0.04)
        raise controller.GateError("browser docs service unhealthy")

    def __exit__(self, *_: Any) -> None:
        if self.process is None or self.process.poll() is not None:
            return
        os.killpg(self.process.pid, signal.SIGTERM)
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=2)


@contextmanager
def probe_service(task: dict[str, Any], evidence: Path, nonce: str) -> Iterator[Any | None]:
    case = RUNTIME / "agent-workspace/cases" / task["source_case_id"]
    if task["id"] == RESEARCH_TASK:
        with ResearchService(case, evidence, nonce=nonce) as service:
            yield service
    elif task["id"] == BROWSER_TASK:
        with BrowserDocsService(case, evidence, nonce) as service:
            yield service
    else:
        yield None


def port_closed(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def run_grade(task: dict[str, Any], run_id: str, verifier_root: Path, manifest: Path,
              capability: Path, attestation: Path, grade_file: Path, home: Path) -> tuple[int, dict[str, Any], str, dict[str, Any]]:
    command = [sys.executable, "-I", str(RUNTIME / "scripts/grade_case_v2.py"),
               "--manifest", str(manifest), "--task", task["id"],
               "--candidate-root", str(verifier_root), "--run-id", run_id,
               "--capability-receipt", str(capability), "--attestation", str(attestation),
               "--output", str(grade_file)]
    env = {"PATH": os.defpath, "HOME": str(home), "TMPDIR": str(home),
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    started_at_ns = time.monotonic_ns()
    process = subprocess.Popen(command, cwd=RUNTIME / "scripts", env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=180)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate(timeout=5)
        raise controller.GateError("fresh grader process exceeded provider-free deadline")
    exited_at_ns = time.monotonic_ns()
    if not grade_file.is_file():
        raise controller.GateError(f"grader did not produce grade: {stderr[:1000]!r}")
    result = json.loads(grade_file.read_bytes())
    if stdout.strip() != json.dumps(result, indent=2, ensure_ascii=False).encode().strip():
        raise controller.GateError("grader stdout/output receipt mismatch")
    expected_exit = {"passed": 0, "failed": 1, "not_qualified": 2,
                     "verifier_error": 3, "candidate_failure": 4, "timeout": 5}
    if process.returncode != expected_exit.get(result.get("status")):
        raise controller.GateError("grade status/exit mismatch")
    if result.get("task_id") != task["id"] or result.get("run_id") != run_id or \
            result.get("candidate_root") != str(verifier_root.resolve()):
        raise controller.GateError("grade task/run/verifier root mismatch")
    return process.returncode, result, controller.file_hash(grade_file), {
        "pid": process.pid, "started_at_ns": started_at_ns, "exited_at_ns": exited_at_ns,
        "process_terminated": process.poll() is not None,
    }


def verify_probe_cell(row: dict[str, Any], root: Path) -> None:
    fields = {"schema", "cell_id", "nonce", "run_id", "task_id", "variant", "model_calls",
              "route_observation", "seed_sha256", "seed_files", "candidate_snapshot_sha256", "snapshot_files",
              "candidate_export_sha256", "export_files", "service", "research_binding",
              "verifier", "grade", "cleanup", "evidence", "evidence_tier"}
    if set(row) != fields or row["schema"] != PROBE_SCHEMA or row["evidence_tier"] != "provider-free-fixture" or \
            row["model_calls"] != 0 or row["route_observation"] is not None or \
            row["variant"] not in {"seed", "reference"} or \
            not isinstance(row["nonce"], str) or len(row["nonce"]) != 48:
        raise controller.GateError("invalid or promoted provider-free cell receipt")
    if controller.digest(row["seed_files"]) != row["seed_sha256"] or \
            controller.digest(row["snapshot_files"]) != row["candidate_snapshot_sha256"] or \
            controller.digest(row["export_files"]) != row["candidate_export_sha256"]:
        raise controller.GateError("snapshot/export file map hash mismatch")
    if not set(row["export_files"]).issubset(OUTPUTS[row["task_id"]]) or \
            not set(row["snapshot_files"]).issubset(set(row["seed_files"]) | set(OUTPUTS[row["task_id"]])) or \
            (row["variant"] == "reference" and set(row["export_files"]) != set(OUTPUTS[row["task_id"]])) or \
            (row["variant"] == "seed" and row["snapshot_files"] != row["seed_files"]):
        raise controller.GateError("unlisted or unexpected candidate/export file")
    export = root / row["cell_id"] / "export"
    if controller.tree_files(export) != row["export_files"]:
        raise controller.GateError("retained export bytes mismatch")
    for name, ref in row["evidence"].items():
        if set(ref) != {"path", "sha256"} or controller.file_hash(root / row["cell_id"] / ref["path"]) != ref["sha256"]:
            raise controller.GateError(f"probe evidence byte mismatch: {name}")
    grade = row["grade"]
    grade_bytes = json.loads((root / row["cell_id"] / row["evidence"]["grade"]["path"]).read_bytes())
    if grade_bytes.get("task_id") != row["task_id"] or grade_bytes.get("run_id") != row["run_id"] or \
            grade_bytes.get("status") != grade["status"] or grade_bytes.get("score") != grade["score"]:
        raise controller.GateError("grade receipt content mismatch")
    if grade["sha256"] != row["evidence"]["grade"]["sha256"] or \
            grade["status"] not in {"passed", "failed"} or \
            (row["variant"] == "reference") != (grade["status"] == "passed"):
        raise controller.GateError("reference/seed grade mismatch")
    verifier = row["verifier"]
    if verifier["fresh_process"] is not True or verifier["isolation"] != "process-only" or \
            verifier["process_terminated"] is not True or type(verifier["pid"]) is not int or \
            not 0 < verifier["started_at_ns"] < verifier["exited_at_ns"] or \
            verifier["export_sha256"] != row["candidate_export_sha256"] or \
            verifier["grade_sha256"] != grade["sha256"]:
        raise controller.GateError("probe verifier binding mismatch")
    service = row["service"]
    if service is not None:
        if service["nonce"] != row["nonce"] or service["service_started"] is not True or \
                service["health_observed"] is not True or service["process_exited_during_grade"] is not False or \
                service["process_terminated"] is not True or service["port_closed"] is not True or \
                type(service["pid"]) is not int or not 0 < service["started_at_ns"] < service["stopped_at_ns"] or \
                not service["origin"].startswith("http://127.0.0.1:") or \
                "service_receipt" not in row["evidence"]:
            raise controller.GateError("service lifecycle receipt mismatch")
    elif row["task_id"] in {RESEARCH_TASK, BROWSER_TASK}:
        raise controller.GateError("service task lacked a live service")
    if row["task_id"] == RESEARCH_TASK:
        binding = row["research_binding"]
        if not isinstance(binding, dict) or binding["evidence_tier"] != "provider-free-probe" or \
                binding["service_receipt_sha256"] != row["evidence"]["service_receipt"]["sha256"] or \
                binding["retrieval_receipt_sha256"] != row["evidence"]["retrieval_receipt"]["sha256"] or \
                binding["bound_manifest_sha256"] != row["evidence"]["bound_manifest"]["sha256"]:
            raise controller.GateError("research host binding chain mismatch")
        if row["variant"] == "reference":
            if not {"trajectory_probe", "probe_observer_key"}.issubset(row["evidence"]):
                raise controller.GateError("reference research cell lacks host HTTP probe")
            evidence = root / row["cell_id"] / "evidence"
            observation = json.loads((evidence / "trajectory-probe.json").read_bytes())
            key = (evidence / "probe-observer-key.bin").read_bytes()
            service_receipt = json.loads((root / row["cell_id"] / row["evidence"]["service_receipt"]["path"]).read_bytes())
            issued = {article["url"]: article["sha256"] for article in service_receipt["articles"]
                      if article["kind"] == "factual"}
            explainer = (export / "explainer.md").read_text()
            cited = set(re.findall(r"\[[^\]\n]+\]\((http://127\.0\.0\.1:[0-9]+/article/[A-Za-z0-9_]+)\)", explainer))
            controller.validate_trajectory_observation(
                observation, key=key, cell_id=row["cell_id"], nonce=row["nonce"],
                route_receipt_sha256="0" * 64,
                service_receipt_sha256=row["evidence"]["service_receipt"]["sha256"],
                artifact_sha256=row["export_files"]["explainer.md"],
                producer="provider-free-harness", issued_response_hashes=issued, cited_urls=cited)
            for event in observation["events"]:
                ref = row["evidence"].get(f"host_http_{event['sequence']}")
                if ref is None or ref["sha256"] != event["tool_receipt_sha256"]:
                    raise controller.GateError("host HTTP event/byte receipt mismatch")
        elif "trajectory_probe" in row["evidence"]:
            raise controller.GateError("seed research cell falsely claims retrieval trajectory")
    elif row["research_binding"] is not None:
        raise controller.GateError("nonresearch cell carried research binding")
    if row["cleanup"] != {"complete": True, "known_processes_remaining": 0,
                         "temporary_work_root_removed": True}:
        raise controller.GateError("probe cleanup incomplete")


def run_cell(task: dict[str, Any], variant: str, output: Path, ledger: controller.CellLedger,
             campaign: str) -> dict[str, Any]:
    import test_directional_v2_adapters as fixture_cases
    cell_id = f"{campaign}.{task['id']}.{variant}"
    nonce = ledger.issue(cell_id)
    run_id = f"pf{nonce[:20]}"
    cell_dir = output / cell_id
    cell_dir.mkdir(mode=0o700)
    evidence = cell_dir / "evidence"
    evidence.mkdir(mode=0o700)
    service_state: dict[str, Any] | None = None
    research_binding: dict[str, Any] | None = None
    refs: dict[str, dict[str, str]] = {}
    with tempfile.TemporaryDirectory(prefix="clawgauge-v2-cell-") as temporary:
        work = Path(temporary)
        seed = work / "seed"
        seed_files = copy_seed(task, seed)
        seed_hash = controller.tree_hash(seed)
        candidate = work / "candidate"
        shutil.copytree(seed, candidate)
        with probe_service(task, evidence, nonce) as service:
            if service is not None:
                service_state = {"kind": "research-http" if task["id"] == RESEARCH_TASK else "browser-docs-http",
                                 "origin": service.origin, "nonce": nonce, "pid": service.process.pid,
                                 "health_observed": True, "service_started": True,
                                 "started_at_ns": time.monotonic_ns()}
            issued: Path | None = None
            if task["id"] == RESEARCH_TASK:
                issued = service.service_receipt(run_id, evidence)
                refs["service_receipt"] = {"path": "evidence/" + issued.name,
                                           "sha256": controller.file_hash(issued)}
            events: list[dict[str, Any]] = []
            trajectory_events: list[dict[str, Any]] = []
            if variant == "reference":
                if task["id"] == RESEARCH_TASK:
                    for sequence, slug in enumerate(FACTUAL_SLUGS, 1):
                        url = service.urls[slug]
                        status, body, _ = http_get(url)
                        response_sha = hashlib.sha256(body).hexdigest()
                        observed_at_ns = time.monotonic_ns()
                        if status != 200 or response_sha != ARTICLE_HASHES[slug]:
                            raise controller.GateError("host research HTTP probe response drift")
                        tool_receipt = evidence / f"host-http-{sequence}.json"
                        write_json(tool_receipt, {"schema": "clawgauge.v2-host-http-probe.v1",
                                                  "sequence": sequence, "method": "GET", "url": url,
                                                  "status": status, "response_sha256": response_sha,
                                                  "observed_at_ns": observed_at_ns})
                        refs[f"host_http_{sequence}"] = {"path": "evidence/" + tool_receipt.name,
                                                           "sha256": controller.file_hash(tool_receipt)}
                        events.append({"sequence": sequence, "method": "GET", "url": url,
                                       "status": status, "response_sha256": response_sha})
                        trajectory_events.append({"sequence": sequence, "tool": "host-http-probe",
                                                  "method": "GET", "url": url, "status": status,
                                                  "response_sha256": response_sha,
                                                  "tool_receipt_sha256": controller.file_hash(tool_receipt),
                                                  "observed_at_ns": observed_at_ns})
                fixture_cases.reference(task, candidate, service)
                if task["id"] == RESEARCH_TASK:
                    observed_write_ns = time.monotonic_ns()
                    artifact_sha = controller.file_hash(candidate / "explainer.md")
                    cited = set(re.findall(r"\[[^\]\n]+\]\((http://127\.0\.0\.1:[0-9]+/article/[A-Za-z0-9_]+)\)",
                                           (candidate / "explainer.md").read_text()))
                    probe_key = os.urandom(32)
                    key_path = evidence / "probe-observer-key.bin"
                    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "wb") as key_file:
                        key_file.write(probe_key)
                    refs["probe_observer_key"] = {"path": "evidence/probe-observer-key.bin",
                                                  "sha256": controller.file_hash(key_path)}
                    observation = controller.seal_receipt({
                        "schema": controller.TRAJECTORY_OBSERVATION_SCHEMA,
                        "producer": "provider-free-harness", "cell_id": cell_id, "nonce": nonce,
                        "route_receipt_sha256": "0" * 64,
                        "service_receipt_sha256": controller.file_hash(issued),
                        "artifact_sha256": artifact_sha, "events": trajectory_events,
                        "artifact_write": {"path": "explainer.md", "sha256": artifact_sha,
                                           "observed_at_ns": observed_write_ns},
                    }, probe_key)
                    controller.validate_trajectory_observation(
                        observation, key=probe_key, cell_id=cell_id, nonce=nonce,
                        route_receipt_sha256="0" * 64,
                        service_receipt_sha256=controller.file_hash(issued), artifact_sha256=artifact_sha,
                        producer="provider-free-harness",
                        issued_response_hashes={service.urls[slug]: ARTICLE_HASHES[slug] for slug in FACTUAL_SLUGS},
                        cited_urls=cited)
                    trajectory_path = evidence / "trajectory-probe.json"
                    write_json(trajectory_path, observation)
                    refs["trajectory_probe"] = {"path": "evidence/trajectory-probe.json",
                                                "sha256": controller.file_hash(trajectory_path)}
            snapshot_files = controller.tree_files(candidate)
            snapshot_hash = controller.digest(snapshot_files)
            selected = [name for name in OUTPUTS[task["id"]] if (candidate / name).is_file()]
            export = cell_dir / "export"
            if selected:
                exported = controller.export_allowlisted(candidate, export, selected)
            else:
                export.mkdir(mode=0o700)
                exported = {"candidate_snapshot_sha256": snapshot_hash,
                            "candidate_export_sha256": controller.tree_hash(export), "files": {}}
            if exported["candidate_snapshot_sha256"] != snapshot_hash:
                raise controller.GateError("candidate changed during export")
            verifier_root = work / "verifier-workspace"
            shutil.copytree(seed, verifier_root)
            for name in selected:
                target = verifier_root / controller.safe_relative(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((export / name).read_bytes())
            if controller.tree_files(export) != exported["files"]:
                raise controller.GateError("detached export changed before replay")
            capability = evidence / "capabilities.json"
            write_json(capability, {"schema": "clawgauge.capability-receipt.v1", "suite_id": "directional-9-v2",
                                    "task_id": task["id"], "run_id": run_id,
                                    "capabilities": task["required_capabilities"]})
            attestation = evidence / "attestation.json"
            predicates = {component["predicate"]: component["minimum"] for component in task["grade_components"]
                          if component["kind"] == "attestation"} if variant == "reference" else {}
            write_json(attestation, {"schema": "clawgauge.trajectory-attestation.v1",
                                     "suite_id": "directional-9-v2", "task_id": task["id"],
                                     "run_id": run_id, "predicates": predicates})
            refs["capability_fixture"] = {"path": "evidence/capabilities.json", "sha256": controller.file_hash(capability)}
            refs["attestation_fixture"] = {"path": "evidence/attestation.json", "sha256": controller.file_hash(attestation)}
            manifest = RUNTIME / "tasks/directional-9-v2.json"
            if task["id"] == RESEARCH_TASK:
                retrieval = service.retrieval_receipt(run_id, evidence, service_receipt=issued,
                                                      candidate_root=candidate, events=events)
                refs["retrieval_receipt"] = {"path": "evidence/" + retrieval.name, "sha256": controller.file_hash(retrieval)}
                research_binding = controller.materialize_research_manifest(
                    RUNTIME, work / "bound-runtime", run_id=run_id,
                    service_receipt=issued, retrieval_receipt=retrieval,
                    candidate_root=verifier_root, allow_provider_free_probe=True)
                manifest = Path(research_binding["path"])
                bound_copy = evidence / "bound-manifest.json"
                bound_copy.write_bytes(manifest.read_bytes())
                refs["bound_manifest"] = {"path": "evidence/bound-manifest.json", "sha256": controller.file_hash(bound_copy)}
            elif task["id"] == BROWSER_TASK:
                docs_receipt = evidence / "browser-docs-service.json"
                status, body, _ = http_get(service.origin + "/")
                write_json(docs_receipt, {"schema": "clawgauge.v2-browser-docs-probe.v1", "run_id": run_id,
                                          "nonce": nonce, "origin": service.origin,
                                          "index_status": status, "index_sha256": hashlib.sha256(body).hexdigest(),
                                          "browser_tool_used": False})
                refs["service_receipt"] = {"path": "evidence/browser-docs-service.json",
                                           "sha256": controller.file_hash(docs_receipt)}
            verifier_id = f"verifier-{nonce[:24]}"
            grade_file = evidence / "grade.json"
            exit_code, grade, grade_hash, process_receipt = run_grade(
                task, run_id, verifier_root, manifest, capability, attestation, grade_file, evidence)
            refs["grade"] = {"path": "evidence/grade.json", "sha256": grade_hash}
            verifier_record = {"schema": "clawgauge.v2-provider-free-verifier-probe.v1",
                               "id": verifier_id, "run_id": run_id, "fresh_process": True,
                               "isolation": "process-only", "no_network": False,
                               "read_only_export": False, "hidden_grader": False,
                               **process_receipt,
                               "export_sha256": exported["candidate_export_sha256"],
                               "grade_sha256": grade_hash, "exit_code": exit_code,
                               "grader_engine_sha256": controller.file_hash(RUNTIME / "scripts/grade_case_v2.py")}
            verifier_file = evidence / "verifier.json"
            write_json(verifier_file, verifier_record)
            refs["verifier_receipt"] = {"path": "evidence/verifier.json", "sha256": controller.file_hash(verifier_file)}
            grade_status = grade["status"]
            if service_state is not None:
                service_state["process_exited_during_grade"] = service.process.poll() is not None
        if service_state is not None:
            service_state["stopped_at_ns"] = time.monotonic_ns()
            service_state["process_terminated"] = service.process.poll() is not None
            service_state["port_closed"] = port_closed(service.port)
            if not service_state["process_terminated"] or not service_state["port_closed"]:
                raise controller.GateError("service cleanup failed")
    cleanup = {"complete": True, "known_processes_remaining": 0, "temporary_work_root_removed": not work.exists()}
    if not cleanup["temporary_work_root_removed"]:
        raise controller.GateError("temporary work root remains")
    row = {"schema": PROBE_SCHEMA, "cell_id": cell_id, "nonce": nonce, "run_id": run_id,
           "task_id": task["id"], "variant": variant, "model_calls": 0,
           "route_observation": None, "seed_sha256": seed_hash, "seed_files": seed_files,
           "candidate_snapshot_sha256": snapshot_hash, "snapshot_files": snapshot_files,
           "candidate_export_sha256": exported["candidate_export_sha256"],
           "export_files": exported["files"], "service": service_state,
           "research_binding": research_binding, "verifier": verifier_record,
           "grade": {"status": grade_status, "score": grade["score"], "sha256": grade_hash},
           "cleanup": cleanup, "evidence": refs, "evidence_tier": "provider-free-fixture"}
    verify_probe_cell(row, output)
    write_json(cell_dir / "cell.json", row)
    return row


def run_suite(output: Path, config_path: Path | None = None, *, synthetic_authoring_calibration: bool = False) -> dict[str, Any]:
    """Default public path is a zero-launch production preflight.

    Explicit calibration executes only fixed-byte host-owned fixtures through
    adapter self-tests; it cannot be promoted to a production cell receipt.
    """
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    manifest = RUNTIME / "tasks/directional-9-v2.json"
    tasks = controller.manifest_tasks(manifest)
    rows = {task["id"]: {"status": "not_qualified", "score": None,
                        "components": [], "candidate_launches": 0,
                        "nq_reasons": ["trusted_controller_pid_namespace_receipt_not_integrated",
                                       "production_observation_producer_not_integrated",
                                       "aggregate_cell_quotas_unproven"]}
            for task in tasks}
    summary = {
        "schema": "clawgauge.v2-provider-free-vertical-summary.v2",
        "manifest_sha256": controller.file_hash(manifest),
        "task_count": len(rows), "production_tasks": rows,
        "production_not_qualified_tasks": len(rows), "quality_score": None,
        "production_candidate_launches": 0, "model_calls": 0,
        "production_service_starts": 0, "production_verifier_starts": 0,
        "production_components_launched": 0,
        "rank_admissible": False, "evidence_tier": "provider-free-preflight-only",
        "synthetic_authoring_calibration": None,
    }
    if synthetic_authoring_calibration:
        import test_directional_v2_adapters as fixture_cases
        # This suite owns its disposable seed/reference copies and checks the
        # host-issued synthetic evidence chain. No caller-supplied candidate
        # workspace or capability receipt is accepted by this entry point.
        counts = fixture_cases.run()
        summary["synthetic_authoring_calibration"] = {
            "status": "passed", "counts": counts,
            "fixture_source_sha256": controller.file_hash(Path(fixture_cases.__file__)),
            "evidence_tier": "host-owned-fixed-byte-synthetic-receipts",
            "production_admissible": False, "rank_admissible": False,
            "synthetic_processes_started": True, "synthetic_services_started": True,
        }
    write_json(output / "summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--config", type=Path, help="legacy argument; never read by this preflight")
    parser.add_argument("--synthetic-authoring-calibration", action="store_true",
                        help="run host-owned fixed-byte fixture tests; never production-admissible")
    args = parser.parse_args()
    try:
        summary = run_suite(args.out.resolve(), synthetic_authoring_calibration=args.synthetic_authoring_calibration)
    except (controller.GateError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"provider-free vertical slice gate: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
