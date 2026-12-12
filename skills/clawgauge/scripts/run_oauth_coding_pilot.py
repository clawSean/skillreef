#!/usr/bin/env python3
"""Prepare and grade a serialized coding pilot transported through ChatGPT OAuth.

This controller never calls a provider. OpenClaw launches each prepared prompt
through an exact model-scoped runtime, then this script validates a detached
receipt and grades the allowlisted file export in an external verifier process.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASE_PATH = ROOT / "scripts" / "run_practical_coding_pilot.py"
SPEC = importlib.util.spec_from_file_location("practical_base", BASE_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("cannot load practical coding base")
BASE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = BASE
SPEC.loader.exec_module(BASE)

MANIFEST_SCHEMA = "clawgauge.practical-coding-oauth.v1"
PLAN_SCHEMA = "clawgauge.practical-coding-oauth-plan.v1"
STATE_SCHEMA = "clawgauge.practical-coding-oauth-state.v1"
RECEIPT_SCHEMA = "clawgauge.practical-coding-oauth-receipt.v1"
SAFE_SESSION = re.compile(r"^[A-Za-z0-9._:-]+$")


def exact(value: Any, required: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != required:
        got = sorted(value) if isinstance(value, dict) else type(value).__name__
        raise BASE.PilotError(f"{label} fields mismatch: {got}")
    return value


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_manifest(path: Path) -> dict[str, Any]:
    data = exact(load_json(path), {
        "schema", "campaign_id", "claim_boundary", "task_manifest", "source_root",
        "runtime_root", "python_executable", "tasks", "route", "repetitions",
        "automatic_retries", "bounds",
    }, "manifest")
    if data["schema"] != MANIFEST_SCHEMA or data["repetitions"] != 1 or data["automatic_retries"] != 0:
        raise BASE.PilotError("OAuth pilot requires its exact schema, one repetition, and zero retries")
    route = exact(data["route"], {
        "id", "provider", "model", "agent_id", "agent_runtime", "auth_mode",
        "max_output_tokens",
    }, "route")
    expected = {
        "provider": "openai", "model": "openai/gpt-6-sol", "agent_id": "clawgauge",
        "agent_runtime": "codex", "auth_mode": "chatgpt_oauth",
    }
    for key, value in expected.items():
        if route.get(key) != value:
            raise BASE.PilotError(f"route {key} must be {value!r}")
    if not isinstance(route["id"], str) or not BASE.SAFE_ROUTE_ID.fullmatch(route["id"]):
        raise BASE.PilotError("unsafe route id")
    route["max_output_tokens"] = BASE.int_field(route["max_output_tokens"], "max_output_tokens", minimum=256, maximum=32768)
    bounds = exact(data["bounds"], {
        "aggregate_token_cap", "input_overhead_tokens", "max_prompt_bytes",
        "response_body_max_bytes", "cell_timeout_seconds", "campaign_timeout_seconds",
        "grader_grace_seconds",
    }, "bounds")
    bounds["aggregate_token_cap"] = BASE.int_field(bounds["aggregate_token_cap"], "aggregate_token_cap", minimum=1000)
    bounds["input_overhead_tokens"] = BASE.int_field(bounds["input_overhead_tokens"], "input_overhead_tokens", minimum=0)
    bounds["max_prompt_bytes"] = BASE.int_field(bounds["max_prompt_bytes"], "max_prompt_bytes", minimum=1024)
    bounds["response_body_max_bytes"] = BASE.int_field(bounds["response_body_max_bytes"], "response_body_max_bytes", minimum=1024)
    bounds["cell_timeout_seconds"] = BASE.int_field(bounds["cell_timeout_seconds"], "cell_timeout_seconds", minimum=30, maximum=1800)
    bounds["campaign_timeout_seconds"] = BASE.int_field(bounds["campaign_timeout_seconds"], "campaign_timeout_seconds", minimum=60, maximum=7200)
    bounds["grader_grace_seconds"] = BASE.int_field(bounds["grader_grace_seconds"], "grader_grace_seconds", minimum=1, maximum=60)
    if not isinstance(data["tasks"], list) or not data["tasks"] or len(set(data["tasks"])) != len(data["tasks"]):
        raise BASE.PilotError("tasks must be a nonempty unique list")
    return data


def prepare(manifest_path: Path, run_dir: Path) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    if run_dir.exists():
        raise BASE.PilotError(f"run directory already exists: {run_dir}")
    run_dir.mkdir(parents=True, mode=0o700)
    prepared, source_root, runtime_root = BASE.prepare_tasks(manifest, ROOT)
    by_id = {item.task["id"]: item for item in prepared}
    cells = []
    for index, task_id in enumerate(manifest["tasks"]):
        item = by_id[task_id]
        cell_id = f"{index + 1:02d}-{manifest['route']['id']}-{task_id}"
        cell_root = run_dir / "cells" / cell_id
        cell_root.mkdir(parents=True, mode=0o700)
        prompt_path = cell_root / "PROMPT.txt"
        prompt_path.write_text(item.prompt, encoding="utf-8")
        cells.append({
            "cell_id": cell_id,
            "task_id": task_id,
            "prompt_path": str(prompt_path.relative_to(run_dir)),
            "prompt_sha256": item.prompt_sha256,
            "estimated_input_tokens": item.estimated_input_tokens,
            "input_upper_tokens": item.input_upper_tokens,
            "output_token_cap": manifest["route"]["max_output_tokens"],
        })
    reserve = sum(row["input_upper_tokens"] + row["output_token_cap"] for row in cells)
    if reserve > manifest["bounds"]["aggregate_token_cap"]:
        raise BASE.PilotError("worst-case token reservation exceeds campaign cap")
    plan = {
        "schema": PLAN_SCHEMA,
        "campaign_id": manifest["campaign_id"],
        "claim_boundary": manifest["claim_boundary"],
        "route": manifest["route"],
        "bounds": manifest["bounds"],
        "source_root": str(source_root),
        "runtime_root": str(runtime_root),
        "task_manifest_sha256": BASE.sha256_file(
            BASE.resolve_manifest_path(ROOT, manifest["task_manifest"], "task_manifest")
        ),
        "source_tree_sha256": BASE.tree_inventory_hash(source_root),
        "runtime_tree_sha256": BASE.tree_inventory_hash(runtime_root),
        "controller_sha256": BASE.sha256_file(Path(__file__)),
        "base_runner_sha256": BASE.sha256_file(BASE_PATH),
        "worst_case_token_reserve": reserve,
        "cells": cells,
    }
    state = {
        "schema": STATE_SCHEMA,
        "campaign_id": manifest["campaign_id"],
        "status": "prepared",
        "next_index": 0,
        "observed_tokens": {"input": 0, "output": 0, "total": 0},
        "results": [],
        "stop_reason": None,
    }
    BASE.write_json(run_dir / "MANIFEST.json", manifest)
    BASE.write_json(run_dir / "PLAN.json", plan)
    BASE.write_json(run_dir / "STATE.json", state)
    return {"status": "prepared", "run_dir": str(run_dir), "cells": len(cells), "worst_case_token_reserve": reserve}


def validate_usage(raw: Any) -> dict[str, int]:
    usage = exact(raw, {"input_tokens", "output_tokens", "total_tokens"}, "usage")
    out = {key: BASE.int_field(value, f"usage.{key}", minimum=0) for key, value in usage.items()}
    if out["total_tokens"] != out["input_tokens"] + out["output_tokens"]:
        raise BASE.PilotError("usage total does not equal input plus output")
    return out


def ingest(run_dir: Path, receipt_path: Path) -> dict[str, Any]:
    plan = load_json(run_dir / "PLAN.json")
    state = load_json(run_dir / "STATE.json")
    if plan.get("schema") != PLAN_SCHEMA or state.get("schema") != STATE_SCHEMA:
        raise BASE.PilotError("invalid plan or state schema")
    if state["status"] in {"blocked", "complete"}:
        raise BASE.PilotError(f"campaign is already {state['status']}")
    index = state["next_index"]
    if index >= len(plan["cells"]):
        raise BASE.PilotError("no pending cell")
    cell = plan["cells"][index]
    receipt = exact(load_json(receipt_path), {
        "schema", "campaign_id", "cell_id", "task_id", "route_id", "provider", "model",
        "agent_id", "agent_runtime", "auth_mode", "fallback_used", "session_key",
        "tool_calls", "transport_status", "transport_note", "elapsed_seconds", "usage", "candidate",
    }, "receipt")
    expected = {
        "schema": RECEIPT_SCHEMA,
        "campaign_id": plan["campaign_id"],
        "cell_id": cell["cell_id"],
        "task_id": cell["task_id"],
        "route_id": plan["route"]["id"],
        "provider": plan["route"]["provider"],
        "model": plan["route"]["model"],
        "agent_id": plan["route"]["agent_id"],
        "agent_runtime": plan["route"]["agent_runtime"],
        "auth_mode": plan["route"]["auth_mode"],
        "fallback_used": False,
        "tool_calls": 0,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            raise BASE.PilotError(f"receipt {key} mismatch")
    if not isinstance(receipt["session_key"], str) or not SAFE_SESSION.fullmatch(receipt["session_key"]):
        raise BASE.PilotError("unsafe session key")
    transport_status = receipt["transport_status"]
    transport_note = receipt["transport_note"]
    if transport_status == "ok":
        if transport_note is not None:
            raise BASE.PilotError("successful transport must not carry a warning")
    elif transport_status == "text_json_recovered":
        if transport_note != "structured_output was not called":
            raise BASE.PilotError("unrecognized structured-output recovery")
    else:
        raise BASE.PilotError("transport status is not admissible")
    elapsed = receipt["elapsed_seconds"]
    if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool) or elapsed < 0:
        raise BASE.PilotError("invalid elapsed_seconds")
    usage = validate_usage(receipt["usage"])
    candidate_bytes = BASE.canonical(receipt["candidate"])
    if len(candidate_bytes) > plan["bounds"]["response_body_max_bytes"]:
        raise BASE.PilotError("candidate response exceeds byte cap")
    files, summary = BASE.parse_candidate(candidate_bytes.decode("utf-8"))
    manifest = load_json(run_dir / "MANIFEST.json")
    prepared, _, _ = BASE.prepare_tasks(manifest, ROOT)
    item = {row.task["id"]: row for row in prepared}[cell["task_id"]]
    BASE.validate_export_contract(item.task, files)
    cell_root = run_dir / "cells" / cell["cell_id"]
    changed_root = cell_root / "changed-files"
    export_root = cell_root / "export"
    BASE.write_export(changed_root, files)
    BASE.write_candidate_workspace(item, export_root, files)
    grade = BASE.grade_export(item, export_root, cell_root, plan["bounds"]["grader_grace_seconds"])
    prior = state["observed_tokens"]
    new_total = prior["total"] + usage["total_tokens"]
    violations = []
    if usage["output_tokens"] > cell["output_token_cap"]:
        violations.append("per_call_output_token_cap")
    if new_total > plan["bounds"]["aggregate_token_cap"]:
        violations.append("aggregate_token_cap")
    result = {
        "cell_id": cell["cell_id"], "task_id": cell["task_id"], "session_key": receipt["session_key"],
        "usage": usage, "elapsed_seconds": elapsed, "summary": summary,
        "changed_paths": sorted(files), "grade": grade,
        "qualified": not violations, "violations": violations,
    }
    BASE.write_json(cell_root / "RECEIPT.json", receipt)
    BASE.write_json(cell_root / "RESULT.json", result)
    state["results"].append(result)
    state["next_index"] += 1
    for key in ("input", "output", "total"):
        state["observed_tokens"][key] += usage[f"{key}_tokens"]
    if violations:
        state["status"] = "blocked"
        state["stop_reason"] = ",".join(violations)
    elif state["next_index"] == len(plan["cells"]):
        state["status"] = "complete"
    else:
        state["status"] = "running"
    BASE.write_json(run_dir / "STATE.json", state)
    BASE.write_json(run_dir / "OUTCOME.json", state)
    return result | {"campaign_status": state["status"]}


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--run-dir", required=True, type=Path)
    i = sub.add_parser("ingest")
    i.add_argument("--run-dir", required=True, type=Path)
    i.add_argument("--receipt", required=True, type=Path)
    args = parser.parse_args()
    try:
        value = prepare(args.manifest.resolve(), args.run_dir.resolve()) if args.command == "prepare" else ingest(args.run_dir.resolve(), args.receipt.resolve())
        print(json.dumps(value, sort_keys=True, separators=(",", ":")))
        return 0
    except (BASE.PilotError, json.JSONDecodeError, OSError, KeyError) as exc:
        print(f"clawgauge OAuth pilot blocked: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
