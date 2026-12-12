#!/usr/bin/env python3
"""Provider-free Directional-9 v2 controller foundation.

This module deliberately has no model, Gateway, SSH, or grader execution path.
Positive production cells require authenticated observation and isolation APIs
which are not currently present. A missing proof is a stop gate, not a mock.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import sys
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any


PLAN_SCHEMA = "clawgauge.v2-controller-plan.v1"
RECEIPT_SCHEMA = "clawgauge.v2-cell-receipt.v1"
AGGREGATE_SCHEMA = "clawgauge.v2-aggregate.v1"
CAPABILITY_SCHEMA = "clawgauge.v2-capability-observation.v1"
ROUTE_OBSERVATION_SCHEMA = "clawgauge.v2-route-observation.v1"
TRAJECTORY_OBSERVATION_SCHEMA = "clawgauge.v2-trajectory-observation.v1"
FRESH_VERIFIER_SCHEMA = "clawgauge.v2-fresh-verifier-observation.v1"
RESEARCH_TASK = "d9v2-t3-web-research-and-cite"
RESEARCH_CELL_BINDING_SCHEMA = "clawgauge.research-cell-binding.v1"
RESEARCH_RECEIPT_BINDING = "clawgauge.research-cell-hmac-ledger.v1"
RESEARCH_BINDING = [
    "--run-id", "{clawgauge_run_id}",
    "--service-receipt", "{clawgauge_service_receipt}",
    "--retrieval-receipt", "{clawgauge_retrieval_receipt}",
]
STATUS_MAPPING = {"schema": "clawgauge.v2-status-map.v1",
                  "engine_to_controller": {"passed": "passed", "failed": "failed",
                                           "candidate_failure": "candidate_failure",
                                           "verifier_error": "verifier_error", "timeout": "timeout",
                                           "not_qualified": "not_qualified"},
                  "controller_only_statuses": ["infrastructure_error"]}
STATUSES = set(STATUS_MAPPING["engine_to_controller"].values()) | set(STATUS_MAPPING["controller_only_statuses"])
QUALITY_STATUSES = {"passed", "failed"}
HEX = re.compile(r"^[0-9a-f]{64}$")
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
CELL_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")
ROUTE_FIELDS = {
    "id", "provider", "model", "runtime", "runtime_version", "adapter",
    "adapter_version", "reasoning", "fast", "fallback", "sandbox", "auth_account",
}
ARTIFACT_NAMES = {
    "agent_profile", "tool_catalog", "route_receipt", "capability_receipt",
    "candidate_snapshot", "candidate_export", "raw_response", "attestation",
    "service_receipt", "verifier_receipt", "grade", "cleanup_receipt",
}
POSITIVE_ARTIFACTS = ARTIFACT_NAMES - {"service_receipt"}
NQ_REASONS = {
    "trusted_controller_pid_namespace_receipt_not_integrated",
    "production_observation_producer_not_integrated",
    "aggregate_cell_quotas_unproven",
    "trusted_coding_candidate_containment_not_integrated",
    "candidate_only_observer_not_integrated",
    "verified_pid_namespace_cell_execution_receipt_absent",
    "toolchain_preflight_unqualified",
    "trusted_route_tool_canary_unavailable",
    "budget_authorization_absent",
}
RECEIPT_FIELDS = {
    "schema", "plan_sha256", "asset_contract_sha256", "cell_id", "sequence",
    "task_id", "trial", "route_id", "route_pins", "nonce", "status", "score",
    "missing_capabilities", "nq_reasons", "model_calls", "retry_count", "components",
    "session_id", "workspace_id", "seed_sha256", "candidate_snapshot_sha256",
    "candidate_export_sha256", "verifier", "cleanup", "timing", "evidence", "mac",
}
PLAN_FIELDS = {
    "schema", "campaign_id", "suite_id", "serial_execution", "automatic_retries",
    "routes", "task_ids", "task_requirements", "asset_contract", "cells",
}
CAPABILITY_TOOLS = {
    "fs.read": {"read", "ls"},
    "fs.write": {"write", "edit", "apply_patch"},
    "process.exec": {"exec", "process"},
    "research.loopback_http": {"web", "exec"},
    "browser.host_loopback": {"browser"},
    "delegate.spawn": {"sessions_spawn"},
}


class GateError(ValueError):
    """A missing or contradictory proof blocks candidate execution."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def file_hash(path: Path) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise GateError(f"non-regular or hardlinked evidence file: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_relative(value: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise GateError("unsafe relative path")
    path = Path(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in value.split("/")):
        raise GateError("unsafe relative path")
    return path


def tree_files(root: Path) -> dict[str, str]:
    """Hash an exact tree; reject symlinks, hardlinks, and special files."""
    if not root.is_dir() or root.is_symlink():
        raise GateError(f"missing or linked tree: {root}")
    files: dict[str, str] = {}
    for base, dirs, names in os.walk(root, followlinks=False):
        for name in dirs:
            target = Path(base) / name
            if not stat.S_ISDIR(target.lstat().st_mode):
                raise GateError(f"linked or special directory: {target}")
        for name in names:
            target = Path(base) / name
            rel = target.relative_to(root).as_posix()
            safe_relative(rel)
            files[rel] = file_hash(target)
    return dict(sorted(files.items()))


def tree_hash(root: Path) -> str:
    return digest(tree_files(root))


def manifest_tasks(manifest_path: Path) -> list[dict[str, Any]]:
    data = json.loads(manifest_path.read_text())
    if data.get("schema") != "clawgauge.manifest.v2" or data.get("suite_id") != "directional-9-v2":
        raise GateError("expected Directional-9 v2 manifest")
    if data.get("status_mapping") != STATUS_MAPPING:
        raise GateError("manifest status mapping drift")
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or len(tasks) != 9:
        raise GateError("suite must have exactly nine tasks")
    ids = [task.get("id") for task in tasks]
    if any(not isinstance(x, str) or not LABEL.fullmatch(x) for x in ids) or len(set(ids)) != 9:
        raise GateError("invalid or duplicate task id")
    for task in tasks:
        expected_binding = task["id"] == RESEARCH_TASK
        if expected_binding != (task.get("controller_binding") == "clawgauge.research-host-binding.v1" and
                               task.get("receipt_binding") == RESEARCH_RECEIPT_BINDING):
            raise GateError("research controller/receipt binding drift")
        if not expected_binding and ("controller_binding" in task or "receipt_binding" in task):
            raise GateError("unexpected controller/receipt binding")
        outputs = task.get("candidate_output_paths")
        if not isinstance(outputs, list) or not outputs or any(not isinstance(value, str) for value in outputs) or \
                len(outputs) != len(set(outputs)):
            raise GateError(f"task {task['id']} lacks unique candidate output allowlist")
        for value in outputs:
            if not re.fullmatch(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*", value) or \
                    ".git" in value.split("/"):
                raise GateError("invalid candidate output allowlist path")
            safe_relative(value)
    return tasks


def freeze_assets(runtime: Path) -> dict[str, Any]:
    """Freeze exact source bytes; this does not prove deployment parity."""
    manifest = runtime / "tasks/directional-9-v2.json"
    tasks = manifest_tasks(manifest)
    graders: dict[str, str] = {}
    for task in tasks:
        graders[task["id"]] = tree_hash(runtime / "graders" / task["id"])
    graders["d9v2-common"] = tree_hash(runtime / "graders/d9v2-common")
    services = {
        case: tree_hash(runtime / "agent-workspace/cases" / case)
        for case in ("t3-web-research-and-cite", "t4-browser-research-and-code")
    }
    return {
        "manifest_sha256": file_hash(manifest),
        "schema_sha256": file_hash(runtime / "tasks/manifest-v2.schema.json"),
        "engine_sha256": file_hash(runtime / "scripts/grade_case_v2.py"),
        "graders_sha256": graders,
        "services_sha256": services,
    }


def validate_routes(routes: Any) -> list[dict[str, Any]]:
    if not isinstance(routes, list) or len(routes) != 4:
        raise GateError("exactly four pinned routes required")
    ids: set[str] = set()
    for route in routes:
        if not isinstance(route, dict) or set(route) != ROUTE_FIELDS:
            raise GateError("route is missing an exact route/runtime/adapter/reasoning/fallback pin")
        if any(not isinstance(route[k], str) or not route[k] for k in ROUTE_FIELDS - {"fast", "fallback"}):
            raise GateError("route pins must be nonempty strings")
        if not LABEL.fullmatch(route["id"]) or route["id"] in ids:
            raise GateError("duplicate or invalid route id")
        ids.add(route["id"])
        if route["model"].split("/", 1)[0] != route["provider"] or "/" not in route["model"]:
            raise GateError("route provider/model mismatch")
        if type(route["fast"]) is not bool or route["fallback"] is not False:
            raise GateError("fast must be explicit and fallback must be false")
    return routes


def make_plan(campaign_id: str, routes: list[dict[str, Any]], runtime: Path) -> dict[str, Any]:
    if not LABEL.fullmatch(campaign_id):
        raise GateError("invalid campaign id")
    routes = validate_routes(routes)
    tasks = manifest_tasks(runtime / "tasks/directional-9-v2.json")
    task_ids = [task["id"] for task in tasks]
    # Four-row Williams Latin square; over 27 task/trial blocks each route is
    # in each position six or seven times, and pair order differs by <= 1.
    latin = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
    cells: list[dict[str, Any]] = []
    for trial in range(1, 4):
        for task_index, task_id in enumerate(task_ids):
            order = latin[(task_index * 3 + trial - 1) % 4]
            for position, route_index in enumerate(order, 1):
                route_id = routes[route_index]["id"]
                cells.append({
                    "sequence": len(cells) + 1,
                    "cell_id": f"{campaign_id}.{task_id}.t{trial}.{route_id}",
                    "task_id": task_id, "trial": trial,
                    "route_id": route_id, "position": position,
                    "max_attempts": 1,
                })
    plan = {
        "schema": PLAN_SCHEMA, "campaign_id": campaign_id,
        "suite_id": "directional-9-v2", "serial_execution": True,
        "automatic_retries": 0, "routes": routes, "task_ids": task_ids,
        "task_requirements": {task["id"]: task["required_capabilities"] for task in tasks},
        "asset_contract": freeze_assets(runtime), "cells": cells,
    }
    validate_plan(plan)
    return plan


def plan_hash(plan: dict[str, Any]) -> str:
    return digest(plan)


def validate_plan(plan: dict[str, Any]) -> None:
    if set(plan) != PLAN_FIELDS or plan.get("schema") != PLAN_SCHEMA or plan.get("suite_id") != "directional-9-v2" or \
            plan.get("serial_execution") is not True or plan.get("automatic_retries") != 0:
        raise GateError("invalid serial zero-retry plan")
    validate_routes(plan.get("routes"))
    cells = plan.get("cells")
    if not isinstance(cells, list) or len(cells) != 108:
        raise GateError("schedule must contain 108 cells")
    if len(set(c.get("cell_id") for c in cells)) != 108:
        raise GateError("duplicate cell id")
    combos = {(c["route_id"], c["task_id"], c["trial"]) for c in cells}
    expected = {(r["id"], t, n) for r in plan["routes"] for t in plan["task_ids"] for n in (1, 2, 3)}
    if combos != expected or len(plan["task_ids"]) != 9:
        raise GateError("schedule coverage mismatch")
    requirements = plan.get("task_requirements")
    if not isinstance(requirements, dict) or set(requirements) != set(plan["task_ids"]) or any(
            not isinstance(values, list) or not values or len(values) != len(set(values)) or
            any(not isinstance(value, str) or value not in CAPABILITY_TOOLS for value in values)
            for values in requirements.values()):
        raise GateError("invalid task capability contract")
    if [c.get("sequence") for c in cells] != list(range(1, 109)) or any(c.get("max_attempts") != 1 for c in cells):
        raise GateError("invalid sequence or retry budget")
    if any(c["cell_id"] != f"{plan['campaign_id']}.{c['task_id']}.t{c['trial']}.{c['route_id']}" for c in cells):
        raise GateError("cell id does not bind campaign/task/trial/route")
    positions = Counter((c["route_id"], c["position"]) for c in cells)
    if any(max(positions[r["id"], p] for p in range(1, 5)) - min(positions[r["id"], p] for p in range(1, 5)) > 1 for r in plan["routes"]):
        raise GateError("schedule position imbalance")
    for block_start in range(0, 108, 4):
        block = cells[block_start:block_start + 4]
        if len({c["route_id"] for c in block}) != 4 or {c["position"] for c in block} != {1, 2, 3, 4} or \
                len({(c["task_id"], c["trial"]) for c in block}) != 1:
            raise GateError("invalid counterbalanced block")
    pair_order = Counter()
    for block_start in range(0, 108, 4):
        order = [c["route_id"] for c in cells[block_start:block_start + 4]]
        for a in order:
            for b in order:
                if a != b and order.index(a) < order.index(b):
                    pair_order[a, b] += 1
    for i, a in enumerate(plan["routes"]):
        for b in plan["routes"][i + 1:]:
            if abs(pair_order[a["id"], b["id"]] - pair_order[b["id"], a["id"]]) > 1:
                raise GateError("schedule pair-order imbalance")


class CellLedger:
    """Private SQLite issuance/consumption ledger; one committed aggregate per cell.

    Legacy unbound issue(cell_id) exists for provider-free fixture runs only. It
    cannot authenticate a controller receipt: receipt verification requires a
    plan-bound issuance recorded with issue(cell_id, plan=plan).
    """

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise GateError("ledger must be private and host-owned")
        self.db = root / "cells.sqlite3"
        if not self.db.exists():
            fd = os.open(self.db, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                         getattr(os, "O_NOFOLLOW", 0), 0o600)
            os.close(fd)
        with self._connect() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS cells (
                cell_id TEXT PRIMARY KEY, plan_sha256 TEXT, nonce TEXT NOT NULL UNIQUE,
                task_id TEXT, route_id TEXT, trial INTEGER, sequence INTEGER,
                consumed_receipt_sha256 TEXT)""")
            con.execute("""CREATE TABLE IF NOT EXISTS research_bindings (
                cell_id TEXT PRIMARY KEY, service_sha256 TEXT NOT NULL,
                retrieval_sha256 TEXT NOT NULL, candidate_root TEXT NOT NULL,
                candidate_sha256 TEXT NOT NULL,
                FOREIGN KEY(cell_id) REFERENCES cells(cell_id))""")
            con.execute("""CREATE TABLE IF NOT EXISTS research_checks (
                cell_id TEXT NOT NULL, check_id TEXT NOT NULL,
                PRIMARY KEY(cell_id, check_id))""")
        os.chmod(self.db, 0o600)

    @contextmanager
    def _connect(self):
        file_info = self.db.lstat()
        if not stat.S_ISREG(file_info.st_mode) or file_info.st_nlink != 1 or \
                file_info.st_uid != os.getuid() or file_info.st_mode & 0o077:
            raise GateError("ledger database must be private, regular, and unlinked")
        con = sqlite3.connect(self.db, timeout=5, isolation_level=None)
        try:
            con.execute("PRAGMA synchronous=FULL")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    def issue(self, cell_id: str, *, plan: dict[str, Any] | None = None) -> str:
        if not isinstance(cell_id, str) or not CELL_LABEL.fullmatch(cell_id):
            raise GateError("invalid cell id")
        cell = None
        if plan is not None:
            validate_plan(plan)
            cell = next((row for row in plan["cells"] if row["cell_id"] == cell_id), None)
            if cell is None:
                raise GateError("cell is absent from issuance plan")
        nonce = secrets.token_hex(24)
        try:
            with self._connect() as con:
                con.execute("BEGIN IMMEDIATE")
                con.execute("INSERT INTO cells VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                            (cell_id, plan_hash(plan) if plan is not None else None, nonce,
                             cell["task_id"] if cell else None, cell["route_id"] if cell else None,
                             cell["trial"] if cell else None, cell["sequence"] if cell else None))
                con.commit()
        except sqlite3.IntegrityError as exc:
            raise GateError("duplicate cell or nonce issuance") from exc
        return nonce

    def verify_issued(self, receipt: dict[str, Any], plan: dict[str, Any]) -> None:
        with self._connect() as con:
            row = con.execute("SELECT plan_sha256, nonce, task_id, route_id, trial, sequence, "
                              "consumed_receipt_sha256 FROM cells WHERE cell_id=?",
                              (receipt["cell_id"],)).fetchone()
        if row is None or row[:6] != (plan_hash(plan), receipt["nonce"], receipt["task_id"],
                                      receipt["route_id"], receipt["trial"], receipt["sequence"]):
            raise GateError("receipt nonce was not issued for this exact plan/cell")
        if row[6] is not None:
            raise GateError("cell receipt has already been consumed")

    def consume_batch(self, receipts: list[dict[str, Any]], plan: dict[str, Any]) -> None:
        """Atomically burn all receipt nonces only after aggregate validation."""
        if not receipts:
            return
        try:
            with self._connect() as con:
                con.execute("BEGIN IMMEDIATE")
                for receipt in receipts:
                    sha = digest(receipt)
                    cursor = con.execute("""UPDATE cells SET consumed_receipt_sha256=?
                        WHERE cell_id=? AND plan_sha256=? AND nonce=? AND task_id=?
                        AND route_id=? AND trial=? AND sequence=?
                        AND consumed_receipt_sha256 IS NULL""",
                        (sha, receipt["cell_id"], plan_hash(plan), receipt["nonce"],
                         receipt["task_id"], receipt["route_id"], receipt["trial"], receipt["sequence"]))
                    if cursor.rowcount != 1:
                        raise GateError("receipt was unissued, mismatched, or already consumed")
                con.commit()
        except sqlite3.Error as exc:
            raise GateError(f"ledger transaction failed: {exc}") from exc

    def claim_research(self, *, plan: dict[str, Any], cell: dict[str, Any], nonce: str,
                       service_sha256: str, retrieval_sha256: str,
                       candidate_root: Path, candidate_sha256: str) -> None:
        """One materialization per issued research cell; component checks consume separately."""
        if cell not in plan["cells"] or cell["task_id"] != RESEARCH_TASK:
            raise GateError("research cell is absent from plan")
        with self._connect() as con:
            con.execute("BEGIN IMMEDIATE")
            issued = con.execute("SELECT plan_sha256,nonce,task_id,route_id,sequence,consumed_receipt_sha256 "
                                 "FROM cells WHERE cell_id=?", (cell["cell_id"],)).fetchone()
            if issued != (plan_hash(plan), nonce, RESEARCH_TASK, cell["route_id"], cell["sequence"], None):
                raise GateError("research nonce was not issued for this active cell")
            try:
                con.execute("INSERT INTO research_bindings VALUES (?,?,?,?,?)",
                            (cell["cell_id"], service_sha256, retrieval_sha256,
                             str(candidate_root.resolve(strict=True)), candidate_sha256))
            except sqlite3.IntegrityError as exc:
                raise GateError("research receipt pair already claimed") from exc
            con.commit()


def policy_snapshot(config_path: Path, agent_id: str = "clawgauge") -> dict[str, Any]:
    """Read agent/tool policy from host config, never from candidate output."""
    config = json.loads(config_path.read_text())
    agent = config.get("agents", {}).get("entries", {}).get(agent_id)
    if not isinstance(agent, dict):
        raise GateError("authoritative agent profile missing")
    scoped = agent.get("tools")
    if not isinstance(scoped, dict) or not isinstance(scoped.get("allow"), list) or not isinstance(scoped.get("deny"), list):
        raise GateError("agent tool allow/deny profile missing")
    if any(not isinstance(x, str) for x in scoped["allow"] + scoped["deny"]):
        raise GateError("invalid agent tool profile")
    # Global tool controls can only further restrict a positive decision.
    global_tools = config.get("tools", {})
    profile = {
        "agent_id": agent_id,
        "agent_tools": {"allow": scoped["allow"], "deny": scoped["deny"]},
        "global_tools_sha256": digest(global_tools),
        "config_sha256": file_hash(config_path),
    }
    profile["sha256"] = digest(profile)
    return profile


def explicitly_denied(capability: str, profile: dict[str, Any]) -> bool:
    aliases = CAPABILITY_TOOLS.get(capability)
    if aliases is None:
        return True
    allow = profile["agent_tools"]["allow"]
    deny = profile["agent_tools"]["deny"]
    return all(any(fnmatch.fnmatchcase(tool, pattern) for pattern in deny) or
               not any(fnmatch.fnmatchcase(tool, pattern) for pattern in allow)
               for tool in aliases)


def verify_capability_observation(
    observation: dict[str, Any], *, key: bytes, cell: dict[str, Any], nonce: str,
    profile: dict[str, Any], plan_sha256: str, required: list[str], now: int | None = None,
) -> None:
    """Validate a trusted observer's signed canary; never mint one here."""
    payload = {k: v for k, v in observation.items() if k != "mac"}
    mac = observation.get("mac")
    if not isinstance(mac, str) or not hmac.compare_digest(mac, hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()):
        raise GateError("unauthenticated capability observation")
    if payload.get("schema") != CAPABILITY_SCHEMA or any(payload.get(k) != v for k, v in (
        ("cell_id", cell["cell_id"]), ("nonce", nonce), ("task_id", cell["task_id"]),
        ("route_id", cell["route_id"]), ("plan_sha256", plan_sha256),
        ("agent_profile_sha256", profile["sha256"]),
    )):
        raise GateError("stale or mismatched capability observation")
    current = int(time.time()) if now is None else now
    if type(payload.get("expires_at")) is not int or payload["expires_at"] <= current or payload["expires_at"] > current + 300:
        raise GateError("expired or overlong capability observation")
    for name in ("tool_catalog_sha256", "route_receipt_sha256", "seed_sha256"):
        if not isinstance(payload.get(name), str) or not HEX.fullmatch(payload[name]):
            raise GateError(f"missing {name} binding")
    canaries = payload.get("canaries")
    if not isinstance(canaries, list) or {c.get("capability") for c in canaries if isinstance(c, dict)} != set(required) or len(canaries) != len(required):
        raise GateError("capability canary set mismatch")
    for canary in canaries:
        if canary.get("outcome") != "success" or not isinstance(canary.get("tool"), str) or \
                not HEX.fullmatch(str(canary.get("tool_receipt_sha256", ""))):
            raise GateError("capability lacks a successful tool receipt")
        if canary["tool"] not in CAPABILITY_TOOLS[canary["capability"]]:
            raise GateError("capability tool mismatch")
        if explicitly_denied(canary["capability"], profile):
            raise GateError("capability contradicted by agent policy")
        if canary["capability"] in {"browser.host_loopback", "research.loopback_http"}:
            if not isinstance(canary.get("issued_url"), str) or not canary["issued_url"].startswith("http://127.0.0.1:") or \
                    canary.get("service_nonce") != nonce:
                raise GateError("loopback canary lacks exact issued URL/nonce")
            if canary["capability"] == "browser.host_loopback" and canary.get("target") != "host":
                raise GateError("browser canary was not host-targeted")
        if canary["capability"] == "delegate.spawn" and not HEX.fullmatch(str(canary.get("terminal_child_receipt_sha256", ""))):
            raise GateError("delegation lacks terminal child receipt")


def preflight(task: dict[str, Any], profile: dict[str, Any], *, observation: dict[str, Any] | None = None,
              observation_key: bytes | None = None, cell: dict[str, Any] | None = None,
              nonce: str | None = None, plan_sha256: str | None = None) -> dict[str, Any]:
    required = task["required_capabilities"]
    denied = sorted(c for c in required if explicitly_denied(c, profile))
    if denied:
        return {"status": "not_qualified", "missing_capabilities": denied,
                "nq_reasons": [], "reason": "agent_policy_denied"}
    if observation is None or observation_key is None or cell is None or nonce is None or plan_sha256 is None:
        return {"status": "not_qualified", "missing_capabilities": [],
                "nq_reasons": ["trusted_route_tool_canary_unavailable"],
                "reason": "trusted_route_tool_canary_unavailable"}
    try:
        verify_capability_observation(observation, key=observation_key, cell=cell, nonce=nonce,
                                      profile=profile, plan_sha256=plan_sha256, required=required)
    except GateError as exc:
        return {"status": "not_qualified", "missing_capabilities": [],
                "nq_reasons": ["trusted_route_tool_canary_unavailable"],
                "reason": "trusted_route_tool_canary_unavailable", "detail": str(exc)}
    return {"status": "qualified", "missing_capabilities": [],
            "nq_reasons": [], "reason": "trusted_canary"}


def export_allowlisted(candidate_root: Path, export_root: Path, paths: list[str]) -> dict[str, Any]:
    """Synthetic-safe byte export. Production requires a task-owned output allowlist and replay boundary."""
    if export_root.exists() or export_root.is_relative_to(candidate_root):
        raise GateError("export destination must be fresh and outside candidate root")
    if not paths or len(paths) != len(set(paths)):
        raise GateError("export needs unique explicit allowlist paths")
    snapshot_sha = tree_hash(candidate_root)
    export_root.mkdir(mode=0o700, parents=True)
    copied: dict[str, str] = {}
    for raw in paths:
        rel = safe_relative(raw)
        source = candidate_root / rel
        source_sha = file_hash(source)
        target = export_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        if file_hash(target) != source_sha:
            raise GateError("export byte mismatch")
        copied[rel.as_posix()] = source_sha
    return {"candidate_snapshot_sha256": snapshot_sha,
            "candidate_export_sha256": tree_hash(export_root), "files": dict(sorted(copied.items()))}


def seal_receipt(payload: dict[str, Any], key: bytes) -> dict[str, Any]:
    if not key or len(key) < 32:
        raise GateError("receipt key must be >=32 bytes and host-only")
    return {**payload, "mac": hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()}


def _signed_payload(record: dict[str, Any], key: bytes, fields: set[str]) -> dict[str, Any]:
    if not isinstance(record, dict) or set(record) != fields | {"mac"}:
        raise GateError("observation fields are not exact")
    if not key or len(key) < 32:
        raise GateError("host observation key must be >=32 bytes")
    payload = {name: value for name, value in record.items() if name != "mac"}
    expected = hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()
    if not isinstance(record["mac"], str) or not hmac.compare_digest(record["mac"], expected):
        raise GateError("unauthenticated host observation")
    return payload


def validate_route_observation(record: dict[str, Any], *, key: bytes, plan: dict[str, Any],
                               cell: dict[str, Any], nonce: str) -> None:
    """Accept only an exact host-signed effective route, never a requested-route echo."""
    fields = {"schema", "cell_id", "nonce", "plan_sha256", "requested", "effective",
              "response", "runtime", "runtime_version", "adapter", "adapter_version",
              "reasoning", "fast", "sandbox", "auth_account", "fallback_used",
              "session_id", "workspace_id", "session_key_absent_before"}
    row = _signed_payload(record, key, fields)
    route = next((item for item in plan["routes"] if item["id"] == cell["route_id"]), None)
    if route is None or row["schema"] != ROUTE_OBSERVATION_SCHEMA or row["cell_id"] != cell["cell_id"] or \
            row["nonce"] != nonce or row["plan_sha256"] != plan_hash(plan):
        raise GateError("route observation cell/plan binding mismatch")
    expected_endpoint = {"provider": route["provider"], "model": route["model"]}
    if any(row[name] != expected_endpoint for name in ("requested", "effective", "response")):
        raise GateError("requested/effective/response route mismatch")
    for name in ("runtime", "runtime_version", "adapter", "adapter_version", "reasoning",
                 "fast", "sandbox", "auth_account"):
        if row[name] != route[name]:
            raise GateError(f"route {name} pin mismatch")
    if row["fallback_used"] is not False or row["session_key_absent_before"] is not True or \
            any(not isinstance(row[name], str) or not row[name] for name in ("session_id", "workspace_id")) or \
            row["session_id"] == row["workspace_id"]:
        raise GateError("fallback, freshness, or session/workspace identity not proved")


def validate_trajectory_observation(record: dict[str, Any], *, key: bytes, cell_id: str,
                                    nonce: str, route_receipt_sha256: str,
                                    service_receipt_sha256: str | None,
                                    artifact_sha256: str, producer: str = "trusted-route-observer",
                                    issued_response_hashes: dict[str, str] | None = None,
                                    cited_urls: set[str] | None = None) -> None:
    """Check ordered host tool events precede the observed artifact write.

    This validates a signed observer input. It does not create one from candidate
    text, and no live route/tool observer is integrated with this controller.
    """
    fields = {"schema", "producer", "cell_id", "nonce", "route_receipt_sha256",
              "service_receipt_sha256", "artifact_sha256", "events", "artifact_write"}
    row = _signed_payload(record, key, fields)
    if row["schema"] != TRAJECTORY_OBSERVATION_SCHEMA or row["producer"] != producer or \
            row["cell_id"] != cell_id or row["nonce"] != nonce or \
            row["route_receipt_sha256"] != route_receipt_sha256 or \
            row["service_receipt_sha256"] != service_receipt_sha256 or \
            row["artifact_sha256"] != artifact_sha256:
        raise GateError("trajectory binding mismatch")
    if producer == "trusted-route-observer" and route_receipt_sha256 == "0" * 64:
        raise GateError("production trajectory lacks a route receipt")
    write = row["artifact_write"]
    if not isinstance(write, dict) or set(write) != {"path", "sha256", "observed_at_ns"} or \
            write["sha256"] != artifact_sha256 or type(write["observed_at_ns"]) is not int or \
            write["observed_at_ns"] <= 0:
        raise GateError("missing trusted artifact write observation")
    events = row["events"]
    if not isinstance(events, list):
        raise GateError("trajectory events must be an array")
    if service_receipt_sha256 is not None and (not isinstance(issued_response_hashes, dict) or
            not isinstance(cited_urls, set) or not cited_urls or
            any(not isinstance(url, str) or not HEX.fullmatch(str(sha))
                for url, sha in issued_response_hashes.items())):
        raise GateError("service-backed trajectory needs issued response hashes and cited URLs")
    previous = 0
    retrieved: list[str] = []
    for index, event in enumerate(events, 1):
        if not isinstance(event, dict) or set(event) != {"sequence", "tool", "method", "url", "status",
                                                        "response_sha256", "tool_receipt_sha256", "observed_at_ns"} or \
                event["sequence"] != index or event["tool"] not in (
                    {"host-http-probe"} if producer == "provider-free-harness" else {"web", "exec", "browser"}) or \
                event["method"] != "GET" or not isinstance(event["url"], str) or \
                event["status"] != 200 or not HEX.fullmatch(str(event["response_sha256"])) or \
                not HEX.fullmatch(str(event["tool_receipt_sha256"])) or \
                type(event["observed_at_ns"]) is not int or not previous < event["observed_at_ns"] < write["observed_at_ns"]:
            raise GateError("unordered, unbound, or post-write trajectory event")
        if issued_response_hashes is not None and issued_response_hashes.get(event["url"]) != event["response_sha256"]:
            raise GateError("retrieval URL or response hash was not issued")
        retrieved.append(event["url"])
        previous = event["observed_at_ns"]
    if service_receipt_sha256 is not None and not events:
        raise GateError("service-backed trajectory has no retrieval events")
    if cited_urls is not None and (len(retrieved) != len(set(retrieved)) or set(retrieved) != cited_urls):
        raise GateError("trusted retrieval events and cited URL set differ")


def validate_fresh_verifier_observation(record: dict[str, Any], *, key: bytes,
                                        cell_id: str, nonce: str, export_sha256: str,
                                        grade_sha256: str, verifier_id: str) -> None:
    fields = {"schema", "cell_id", "nonce", "verifier_id", "export_sha256",
              "grade_sha256", "isolation", "fresh", "read_only_export",
              "hidden_grader", "no_network", "cleanup_complete", "descendants_remaining"}
    row = _signed_payload(record, key, fields)
    if row["schema"] != FRESH_VERIFIER_SCHEMA or row["cell_id"] != cell_id or row["nonce"] != nonce or \
            row["verifier_id"] != verifier_id or row["export_sha256"] != export_sha256 or \
            row["grade_sha256"] != grade_sha256 or row["isolation"] != "os-contained" or \
            any(row[name] is not True for name in ("fresh", "read_only_export", "hidden_grader",
                                                    "no_network", "cleanup_complete")) or \
            row["descendants_remaining"] != 0:
        raise GateError("fresh OS verifier proof missing or mismatched")


def host_evidence_bytes(path: Path, candidate_root: Path, *, private: bool = False) -> bytes:
    """Reject candidate-reachable host evidence, hardlinks, and linked paths."""
    if not path.is_absolute() or path.is_symlink():
        raise GateError("host evidence must be an absolute unlinked path")
    candidate = candidate_root.resolve(strict=True)
    resolved = path.resolve(strict=True)
    info = path.lstat()
    if resolved.is_relative_to(candidate) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise GateError("host evidence is candidate-owned, nonregular, or hardlinked")
    if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise GateError("host secret/ledger must be private and owner-only")
    for alias in candidate.rglob("*"):
        alias_info = alias.lstat()
        if stat.S_ISREG(alias_info.st_mode) and (alias_info.st_dev, alias_info.st_ino) == (info.st_dev, info.st_ino):
            raise GateError("host evidence has candidate inode alias")
        if stat.S_ISLNK(alias_info.st_mode):
            target = alias.resolve(strict=False)
            if resolved == target or resolved.is_relative_to(target):
                raise GateError("host evidence is reachable through candidate symlink")
    return resolved.read_bytes()


def materialize_research_manifest(runtime: Path, destination: Path, *, run_id: str,
                                  service_receipt: Path, retrieval_receipt: Path,
                                  candidate_root: Path, allow_provider_free_probe: bool = False,
                                  plan: dict[str, Any] | None = None, cell_id: str | None = None,
                                  ledger: CellLedger | None = None,
                                  receipt_key_file: Path | None = None) -> dict[str, Any]:
    """Bind canonical research argv to host files in a private per-run runtime.

    The source manifest is the only template. The derived manifest is an
    execution artifact, not a separately edited test manifest. Its grader
    symlink is for the local provider-free probe, not an OS isolation claim.
    """
    if not isinstance(run_id, str) or not LABEL.fullmatch(run_id):
        raise GateError("invalid research run id")
    if destination.exists() or destination.is_relative_to(candidate_root):
        raise GateError("bound runtime must be fresh and outside candidate root")
    service_raw = host_evidence_bytes(service_receipt, candidate_root)
    retrieval_raw = host_evidence_bytes(retrieval_receipt, candidate_root)
    service = json.loads(service_raw)
    retrieval = json.loads(retrieval_raw)
    if any(item.get("suite_id") != "directional-9-v2" or item.get("task_id") != RESEARCH_TASK or
           item.get("run_id") != run_id for item in (service, retrieval)) or \
            service.get("schema") != "clawgauge.research-service-receipt.v1" or \
            retrieval.get("schema") != "clawgauge.research-retrieval-receipt.v1" or \
            service.get("instance_nonce") != retrieval.get("instance_nonce") or \
            retrieval.get("service_receipt_sha256") != file_hash(service_receipt):
        raise GateError("research service/retrieval receipt binding mismatch")
    producer = service.get("producer")
    if producer != retrieval.get("producer") or producer not in {"trusted-controller", "provider-free-harness"}:
        raise GateError("research producer mismatch")
    if producer == "provider-free-harness" and not allow_provider_free_probe:
        raise GateError("provider-free receipts are probe-only")
    if producer == "trusted-controller" and (plan is None or cell_id is None or ledger is None or receipt_key_file is None):
        raise GateError("production research key, plan, and ledger observer unavailable")
    if producer == "trusted-controller":
        for path in (service_receipt, retrieval_receipt):
            info = path.lstat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise GateError("production research receipts must be private host-owned files")
    artifact = candidate_root / "explainer.md"
    artifact_sha = None
    if artifact.is_file() and not artifact.is_symlink():
        artifact_sha = file_hash(artifact)
        if retrieval.get("artifact_sha256") != artifact_sha:
            raise GateError("retrieval receipt does not bind candidate artifact bytes")
    elif retrieval.get("artifact_sha256") is not None:
        raise GateError("retrieval receipt claims an absent artifact")
    production_args: list[str] = []
    if producer == "trusted-controller":
        validate_plan(plan)
        cell = next((row for row in plan["cells"] if row["cell_id"] == cell_id), None)
        if cell is None or cell["task_id"] != RESEARCH_TASK or artifact_sha is None:
            raise GateError("production research cell/candidate mismatch")
        key = host_evidence_bytes(receipt_key_file, candidate_root, private=True)
        host_evidence_bytes(ledger.db, candidate_root, private=True)
        if len(key) < 32:
            raise GateError("production research key is too short")
        if not isinstance(service.get("binding"), dict):
            raise GateError("research service binding is missing")
        binding = {"schema": RESEARCH_CELL_BINDING_SCHEMA, "plan_sha256": plan_hash(plan),
                   "cell_id": cell_id, "task_id": RESEARCH_TASK, "route_id": cell["route_id"],
                   "sequence": cell["sequence"], "nonce": service.get("binding", {}).get("nonce"),
                   "candidate_root": str(candidate_root.resolve(strict=True)),
                   "candidate_sha256": tree_hash(candidate_root)}
        if not isinstance(binding["nonce"], str) or not re.fullmatch(r"[0-9a-f]{48}", binding["nonce"]):
            raise GateError("research binding has no fresh cell nonce")
        for item in (service, retrieval):
            payload = {name: value for name, value in item.items() if name != "mac"}
            expected = hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()
            if item.get("binding") != binding or not isinstance(item.get("mac"), str) or \
                    not hmac.compare_digest(item["mac"], expected):
                raise GateError("unauthenticated or mismatched research receipt")
        ledger.claim_research(plan=plan, cell=cell, nonce=binding["nonce"],
                              service_sha256=hashlib.sha256(service_raw).hexdigest(),
                              retrieval_sha256=hashlib.sha256(retrieval_raw).hexdigest(),
                              candidate_root=candidate_root, candidate_sha256=binding["candidate_sha256"])
        production_args = ["--receipt-key-file", str(receipt_key_file), "--ledger-db", str(ledger.db),
                           "--plan-sha256", plan_hash(plan), "--cell-id", cell_id,
                           "--route-id", cell["route_id"], "--sequence", str(cell["sequence"]),
                           "--cell-nonce", binding["nonce"]]
    source = runtime / "tasks/directional-9-v2.json"
    manifest = json.loads(source.read_text())
    manifest_tasks(source)
    task = next((item for item in manifest["tasks"] if item["id"] == RESEARCH_TASK), None)
    if task is None or task.get("controller_binding") != "clawgauge.research-host-binding.v1" or \
            task.get("receipt_binding") != RESEARCH_RECEIPT_BINDING:
        raise GateError("canonical research controller binding missing")
    values = {"{clawgauge_run_id}": run_id,
              "{clawgauge_service_receipt}": str(service_receipt),
              "{clawgauge_retrieval_receipt}": str(retrieval_receipt)}
    count = 0
    for component in task["grade_components"]:
        if component["kind"] != "python":
            continue
        argv = component.get("argv")
        if not isinstance(argv, list) or argv[-len(RESEARCH_BINDING):] != RESEARCH_BINDING:
            raise GateError("canonical research component lacks exact host binding argv")
        component["argv"] = [values.get(arg, arg) for arg in argv]
        if allow_provider_free_probe:
            component["argv"].append("--allow-synthetic-receipts")
        else:
            component["argv"].extend(production_args)
        count += 1
    if count != 6:
        raise GateError("research component set changed unexpectedly")
    destination.mkdir(mode=0o700, parents=True)
    (destination / "tasks").mkdir(mode=0o700)
    (destination / "graders").symlink_to((runtime / "graders").resolve(), target_is_directory=True)
    bound = destination / "tasks/directional-9-v2.json"
    bound.write_bytes(canonical(manifest) + b"\n")
    return {"path": str(bound), "source_manifest_sha256": file_hash(source),
            "bound_manifest_sha256": file_hash(bound), "service_receipt_sha256": file_hash(service_receipt),
            "retrieval_receipt_sha256": file_hash(retrieval_receipt),
            "evidence_tier": "provider-free-probe" if allow_provider_free_probe else "authenticated-contract-only",
            "rank_admissible": False}


def verify_receipt(receipt: dict[str, Any], plan: dict[str, Any], key: bytes,
                   artifact_root: Path | None = None, *, ledger: CellLedger,
                   synthetic_test_only: bool = False) -> None:
    """Verify receipt integrity, schedule binding, semantics, and optional artifact bytes."""
    validate_plan(plan)
    if artifact_root is None and not synthetic_test_only:
        raise GateError("artifact byte root required; hashes-only receipts are test-only")
    if set(receipt) != RECEIPT_FIELDS:
        raise GateError("unexpected or missing cell receipt fields")
    payload = {k: v for k, v in receipt.items() if k != "mac"}
    mac = receipt.get("mac")
    if not isinstance(key, bytes) or len(key) < 32:
        raise GateError("receipt verification key must be host-only and at least 32 bytes")
    if not isinstance(mac, str) or not hmac.compare_digest(mac, hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()):
        raise GateError("forged or modified cell receipt")
    if payload.get("schema") != RECEIPT_SCHEMA or payload.get("plan_sha256") != plan_hash(plan):
        raise GateError("receipt plan/schema mismatch")
    cell = next((c for c in plan["cells"] if c["cell_id"] == payload.get("cell_id")), None)
    if cell is None or any(payload.get(k) != cell[k] for k in ("task_id", "trial", "route_id", "sequence")):
        raise GateError("receipt cell mismatch")
    if not isinstance(payload.get("nonce"), str) or not re.fullmatch(r"[0-9a-f]{48}", payload["nonce"]):
        raise GateError("invalid fresh nonce")
    if not isinstance(ledger, CellLedger):
        raise GateError("durable cell ledger required")
    ledger.verify_issued(payload, plan)
    route = next(r for r in plan["routes"] if r["id"] == cell["route_id"])
    if payload.get("route_pins") != route or payload.get("asset_contract_sha256") != digest(plan["asset_contract"]):
        raise GateError("route or frozen asset contract mismatch")
    status, score = payload.get("status"), payload.get("score")
    if status not in STATUSES:
        raise GateError("unknown cell status")
    if status in QUALITY_STATUSES and not synthetic_test_only:
        raise GateError("trusted route/trajectory/fresh-verifier producer not integrated; quality cells cannot be admitted")
    if status in QUALITY_STATUSES:
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1:
            raise GateError("quality outcome needs finite score")
    elif score is not None:
        raise GateError("non-quality outcome must have null score")
    if type(payload.get("model_calls")) is not int or payload["model_calls"] not in (0, 1):
        raise GateError("model call count must be 0 or 1")
    if payload.get("retry_count") != 0:
        raise GateError("automatic retry forbidden")
    cleanup = payload.get("cleanup")
    if not isinstance(cleanup, dict) or cleanup.get("complete") is not True or cleanup.get("descendants_remaining") != 0:
        if status != "infrastructure_error":
            raise GateError("cleanup failure must be infrastructure_error")
    timing = payload.get("timing")
    if not isinstance(timing, dict) or any(type(timing.get(k)) is not int or timing[k] < 0 for k in ("cell_budget_seconds", "cleanup_grace_seconds", "elapsed_seconds")):
        raise GateError("missing timeout/cleanup budget receipt")
    if status == "timeout" and timing.get("timed_out") is not True:
        raise GateError("timeout status lacks timeout observation")
    if status != "timeout" and timing.get("timed_out") is True and status != "infrastructure_error":
        raise GateError("timed-out cell mislabeled")
    if status in QUALITY_STATUSES and timing["elapsed_seconds"] > timing["cell_budget_seconds"]:
        raise GateError("quality outcome exceeded cell budget")
    evidence = payload.get("evidence")
    if not isinstance(evidence, dict) or not set(evidence).issubset(ARTIFACT_NAMES):
        raise GateError("invalid evidence map")
    for name, ref in evidence.items():
        if not isinstance(ref, dict) or set(ref) != {"path", "sha256"} or not HEX.fullmatch(str(ref["sha256"])):
            raise GateError(f"invalid {name} artifact reference")
        rel = safe_relative(ref["path"])
        if artifact_root is not None and file_hash(artifact_root / rel) != ref["sha256"]:
            raise GateError(f"{name} artifact byte mismatch")
    if "cleanup_receipt" in evidence and cleanup.get("receipt_sha256") != evidence["cleanup_receipt"]["sha256"]:
        raise GateError("cleanup receipt hash mismatch")
    if status == "not_qualified":
        missing = payload.get("missing_capabilities")
        reasons = payload.get("nq_reasons")
        if payload["model_calls"] != 0 or payload.get("components") != [] or \
                not isinstance(missing, list) or len(missing) != len(set(missing)) or \
                not set(missing).issubset(plan["task_requirements"][cell["task_id"]]) or \
                not isinstance(reasons, list) or len(reasons) != len(set(reasons)) or \
                not set(reasons).issubset(NQ_REASONS) or not (missing or reasons):
            raise GateError("NQ must have no model calls/components and an explicit capability gap or structured reason")
        if any(name in evidence for name in POSITIVE_ARTIFACTS - {"agent_profile", "tool_catalog", "cleanup_receipt"}):
            raise GateError("NQ cannot carry candidate/grade artifacts")
        if any(payload.get(name) is not None for name in ("seed_sha256", "candidate_snapshot_sha256", "candidate_export_sha256")):
            raise GateError("NQ cannot have candidate/seed hashes")
    elif status in QUALITY_STATUSES:
        if payload["model_calls"] != 1 or not isinstance(payload.get("components"), list) or not payload["components"]:
            raise GateError("quality outcome needs one call and components")
        if not POSITIVE_ARTIFACTS.issubset(evidence):
            raise GateError("positive cell lacks evidence chain")
        if any(not isinstance(payload.get(name), str) or not HEX.fullmatch(payload[name])
               for name in ("seed_sha256", "candidate_snapshot_sha256", "candidate_export_sha256")):
            raise GateError("positive cell lacks seed/snapshot/export hashes")
        verifier = payload.get("verifier")
        if not isinstance(verifier, dict) or verifier.get("fresh") is not True or not verifier.get("id") or \
                verifier.get("export_sha256") != payload["candidate_export_sha256"] or \
                verifier.get("receipt_sha256") != evidence["verifier_receipt"]["sha256"]:
            raise GateError("missing fresh verifier/export binding")
        if payload.get("missing_capabilities") != [] or payload.get("nq_reasons") != [] or cleanup.get("complete") is not True:
            raise GateError("quality outcome has a capability or cleanup gap")
    else:
        if payload.get("nq_reasons") != []:
            raise GateError("non-NQ outcome carried NQ reasons")
        if payload.get("components") not in ([], None):
            raise GateError("error outcome cannot carry scored components")


def aggregate_quota_gate(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Rank only with signed, per-cell controller observations of aggregate quotas.

    RLIMIT_NPROC/AS/CPU and a tmpfs size are not aggregate cell limits. The
    current Apple Container helper reports all three aggregate booleans false;
    it therefore cannot produce an admissible observation.
    """
    missing = []
    for row in receipts:
        if row.get("status") not in QUALITY_STATUSES:
            missing.append(row.get("cell_id", "unknown"))
            continue
        proof = (row.get("verifier") or {}).get("resource_enforcement")
        if not isinstance(proof, dict) or proof.get("source") != "trusted-controller" or \
                proof.get("cell_id") != row.get("cell_id") or \
                proof.get("aggregate_cell_cpu_quota") is not True or \
                proof.get("aggregate_cell_memory_quota") is not True or \
                proof.get("aggregate_cell_process_quota") is not True or \
                any(type(proof.get(name)) is not int or proof[name] <= 0 for name in
                    ("aggregate_cpu_seconds", "aggregate_memory_bytes", "aggregate_processes")):
            missing.append(row.get("cell_id", "unknown"))
    return {"admissible": len(receipts) == 108 and not missing,
            "required": ["aggregate_cell_cpu_quota", "aggregate_cell_memory_quota",
                         "aggregate_cell_process_quota"],
            "missing_cells": missing}


def aggregate(plan: dict[str, Any], receipts: list[dict[str, Any]], key: bytes,
              artifact_root: Path | None = None, *, ledger: CellLedger,
              synthetic_test_only: bool = False) -> dict[str, Any]:
    validate_plan(plan)
    seen_cells: set[str] = set()
    seen_nonces: set[str] = set()
    identities = {"session_id": set(), "workspace_id": set(), "verifier_id": set()}
    records: dict[str, dict[str, Any]] = {}
    for receipt in receipts:
        verify_receipt(receipt, plan, key, artifact_root, ledger=ledger, synthetic_test_only=synthetic_test_only)
        cid, nonce = receipt["cell_id"], receipt["nonce"]
        if cid in seen_cells or nonce in seen_nonces:
            raise GateError("duplicate cell id or nonce")
        seen_cells.add(cid); seen_nonces.add(nonce)
        if receipt["status"] != "not_qualified":
            for key_name, value in (("session_id", receipt.get("session_id")),
                                    ("workspace_id", receipt.get("workspace_id"))):
                if receipt["model_calls"] == 1 and (not isinstance(value, str) or not value):
                    raise GateError(f"missing {key_name}")
                if value is not None:
                    if not isinstance(value, str) or value in identities[key_name]:
                        raise GateError(f"reused {key_name}")
                    identities[key_name].add(value)
            verifier_id = (receipt.get("verifier") or {}).get("id")
            if verifier_id is not None:
                if not isinstance(verifier_id, str) or not verifier_id or verifier_id in identities["verifier_id"]:
                    raise GateError("reused verifier_id")
                identities["verifier_id"].add(verifier_id)
        records[cid] = receipt
    per_route: dict[str, Any] = {}
    for route in plan["routes"]:
        rid = route["id"]
        route_cells = [c for c in plan["cells"] if c["route_id"] == rid]
        observed = [records[c["cell_id"]] for c in route_cells if c["cell_id"] in records]
        quality = [r for r in observed if r["status"] in QUALITY_STATUSES]
        gaps = Counter(cap for r in observed if r["status"] == "not_qualified" for cap in r["missing_capabilities"])
        task_qualified = [task for task in plan["task_ids"] if all(
            records.get(c["cell_id"], {}).get("status") in QUALITY_STATUSES
            for c in route_cells if c["task_id"] == task)]
        per_route[rid] = {
            "cells_planned": 27, "cells_observed": len(observed),
            "status_counts": dict(sorted(Counter(r["status"] for r in observed).items())),
            "qualified_cells": len(quality),
            "qualified_tasks": len(task_qualified), "qualified_task_ids": task_qualified,
            "full_suite_qualified": len(task_qualified) == 9,
            "quality_mean": round(sum(r["score"] for r in quality) / len(quality), 6) if quality else None,
            "capability_gaps": dict(sorted(gaps.items())),
        }
    quota_gate = aggregate_quota_gate(receipts)
    pairwise = []
    for index, a in enumerate(plan["routes"]):
        for b in plan["routes"][index + 1:]:
            pairs = []
            for task in plan["task_ids"]:
                for trial in (1, 2, 3):
                    ra = next((r for r in receipts if r["route_id"] == a["id"] and r["task_id"] == task and r["trial"] == trial), None)
                    rb = next((r for r in receipts if r["route_id"] == b["id"] and r["task_id"] == task and r["trial"] == trial), None)
                    if ra and rb and ra["status"] in QUALITY_STATUSES and rb["status"] in QUALITY_STATUSES:
                        pairs.append((ra["score"], rb["score"]))
            pairwise.append({"routes": [a["id"], b["id"]], "paired_qualified_cells": len(pairs),
                             "paired_coverage": f"{len(pairs)}/27",
                             "mean_score_delta": round(sum(x - y for x, y in pairs) / len(pairs), 6) if pairs else None,
                             "rank_admissible": not synthetic_test_only and quota_gate["admissible"] and len(pairs) == 27 and per_route[a["id"]]["full_suite_qualified"] and per_route[b["id"]]["full_suite_qualified"]})
    ledger.consume_batch(receipts, plan)
    return {"schema": AGGREGATE_SCHEMA, "campaign_id": plan["campaign_id"],
            "plan_sha256": plan_hash(plan), "cells_planned": 108,
            "cells_observed": len(receipts), "route_coverage": per_route,
            "pairwise_qualified_intersections": pairwise,
            "aggregate_quota_gate": quota_gate,
            "campaign_full_suite_qualified": all(r["full_suite_qualified"] for r in per_route.values()),
            "evidence_tier": "synthetic-test-only" if synthetic_test_only else "production-receipt-validated",
            "rank_admissible": not synthetic_test_only and quota_gate["admissible"] and len(receipts) == 108 and all(r["full_suite_qualified"] for r in per_route.values())}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def provider_free_dry_run(config_path: Path, manifest_path: Path) -> dict[str, Any]:
    """Attempt the nine-card slice; stop honestly at the first unproven gate."""
    profile = policy_snapshot(config_path)
    tasks = manifest_tasks(manifest_path)
    rows = {}
    for task in tasks:
        result = preflight(task, profile)
        rows[task["id"]] = {
            **result,
            "stage": "capability_preflight",
            "service": "not_started", "candidate_artifact": "not_loaded",
            "export": "not_started", "fresh_verifier": "not_started",
            "grade": "not_started", "cleanup": "no_resources_started",
        }
    return {
        "schema": "clawgauge.v2-provider-free-dry-run.v1",
        "agent_profile_sha256": profile["sha256"],
        "config_sha256": profile["config_sha256"],
        "manifest_sha256": file_hash(manifest_path),
        "stop_gate": "capability_preflight",
        "tasks": rows,
        "aggregate": {"qualified_tasks": 0, "not_qualified_tasks": len(rows),
                      "score": None, "full_suite_qualified": False},
        "model_calls": 0, "service_starts": 0, "verifier_starts": 0,
        "cleanup": {"complete": True, "resources_started": 0},
    }


def write_json(path: Path, value: Any, *, overwrite: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w" if overwrite else "x", encoding="utf-8") as report:
        report.write(json.dumps(value, indent=2, sort_keys=True) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan_parser = sub.add_parser("plan", help="generate a deterministic provider-free 108-cell schedule")
    plan_parser.add_argument("--campaign-id", required=True)
    plan_parser.add_argument("--route-pins", type=Path, required=True)
    plan_parser.add_argument("--runtime", type=Path, required=True)
    plan_parser.add_argument("--out", type=Path, required=True)
    check_parser = sub.add_parser("policy-preflight", help="read authoritative policy; no model call")
    check_parser.add_argument("--config", type=Path, required=True)
    check_parser.add_argument("--manifest", type=Path, required=True)
    check_parser.add_argument("--out", type=Path, required=True)
    dry_parser = sub.add_parser("dry-run", help="nine-card provider-free vertical slice; stop at unproven preflight")
    dry_parser.add_argument("--config", type=Path, required=True)
    dry_parser.add_argument("--manifest", type=Path, required=True)
    dry_parser.add_argument("--out", type=Path, required=True)
    for subparser in (plan_parser, check_parser, dry_parser):
        subparser.add_argument("--overwrite", action="store_true", help="deliberately replace an existing report")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            write_json(args.out, make_plan(args.campaign_id, load_json(args.route_pins), args.runtime), overwrite=args.overwrite)
        elif args.command == "dry-run":
            write_json(args.out, provider_free_dry_run(args.config, args.manifest), overwrite=args.overwrite)
        else:
            profile = policy_snapshot(args.config)
            tasks = manifest_tasks(args.manifest)
            results = {task["id"]: preflight(task, profile) for task in tasks}
            write_json(args.out, {"schema": "clawgauge.v2-policy-preflight.v1", "agent_profile_sha256": profile["sha256"],
                                  "config_sha256": profile["config_sha256"], "tasks": results,
                                  "model_calls": 0, "gate": "trusted_route_tool_canary_unavailable"}, overwrite=args.overwrite)
    except (GateError, OSError, ValueError, TypeError, KeyError) as exc:
        print(f"controller gate: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
