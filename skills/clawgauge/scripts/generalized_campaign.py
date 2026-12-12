#!/usr/bin/env python3
"""Provider-free generalized campaign freeze, scheduler, and receipt analyzer.

No model, provider, network, Gateway, config, or execution adapter is imported.
Production admission is deliberately blocked by unresolved activation gates.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import importlib.util
import itertools
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "runs/20260929T1358-capability-expansion/reviews/generalized-campaign-protocol.json"
FROZEN_PROTOCOL_SHA256 = "94ff4991e4b1b2d218500dd43486de1e66e9a3ca21856c2d6afed6f611cb6ed0"
PROTOCOL_SCHEMA = "clawgauge.generalized-campaign-protocol.v1"
PLAN_SCHEMA = "clawgauge.generalized-campaign-plan.v1"
INVENTORY_SCHEMA = "clawgauge.generalized-campaign-exact-preflight.v1"
AGENT_SPECS_SCHEMA = "clawgauge.generalized-campaign-agent-spec-index.v1"
AGENT_SPEC_SCHEMA = "clawgauge.generalized-campaign-agent-spec.v1"
CONDITIONS = {"default", "tools", "no-tools", "reasoning-high", "fast"}
RECEIPT_SCHEMA = "clawgauge.generalized-campaign-cell.v1"
EVIDENCE_SCHEMA = "clawgauge.generalized-campaign-evidence.v1"
ANALYSIS_SCHEMA = "clawgauge.generalized-campaign-analysis.v1"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX48 = re.compile(r"^[0-9a-f]{48}$")
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")
VALID_STATUSES = {"passed", "failed", "candidate_failure", "refused", "timeout",
                  "not_qualified", "verifier_error", "infrastructure_error"}
RUNNABLE_STATUSES = {"passed", "failed", "candidate_failure", "refused", "timeout"}
QUALITY_STATUSES = {"passed", "failed"}
EVIDENCE_NAMES = {"route", "toolchain", "cleanup", "verifier", "output", "export", "grade"}
RECEIPT_FIELDS = {"schema", "plan_sha256", "cell_id", "nonce", "stratum", "task_id",
                  "attempt", "route", "requested_route", "resolved_route",
                  "response_route", "runtime", "runtime_version", "fallback_used",
                  "status", "score", "model_calls", "retry_count", "session_id",
                  "workspace_id", "export_id", "verifier_id", "grader_identity",
                  "output_sha256", "export_sha256", "toolchain_canary_sha256",
                  "cleanup_sha256", "evidence", "nq_reason", "timeout_phase",
                  "timed_out", "producer", "mac"}


class GateError(ValueError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(value: Any) -> str:
    return sha(canonical(value))


def file_hash(path: Path) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise GateError("evidence must be a regular singly linked file")
    return sha(path.read_bytes())


def analyzer_hash(path: Path) -> str:
    """Pin the full analyzer except its protocol-digest back-reference.

    The back-reference is independently checked against protocol bytes, so
    this avoids an impossible mutual full-file SHA-256 fixed point.
    """
    source = path.read_bytes()
    normalized, count = re.subn(
        rb'FROZEN_PROTOCOL_SHA256 = "[0-9a-f]{64}"',
        b'FROZEN_PROTOCOL_SHA256 = "' + b'0' * 64 + b'"', source)
    if count != 1:
        raise GateError("analyzer protocol anchor missing or ambiguous")
    return sha(normalized)


def private_path(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise GateError("production evidence/key/ledger must be private and host-owned")
    if directory and not stat.S_ISDIR(info.st_mode):
        raise GateError("expected private directory")
    if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise GateError("expected private regular file")


def safe_ref(root: Path, ref: dict[str, str]) -> Path:
    if not isinstance(ref, dict) or set(ref) != {"path", "sha256"}:
        raise GateError("bad evidence reference")
    rel = ref["path"]
    if not isinstance(rel, str) or not rel or "\\" in rel or rel.startswith("/") or not HEX64.fullmatch(str(ref["sha256"])):
        raise GateError("unsafe evidence reference")
    if any(part in {"", ".", ".."} for part in rel.split("/")):
        raise GateError("unsafe evidence path")
    target = root
    for part in rel.split("/"):
        target = target / part
        if target.is_symlink():
            raise GateError("linked evidence path")
    if file_hash(target) != ref["sha256"]:
        raise GateError("evidence byte hash mismatch")
    return target


def load_protocol(path: Path = PROTOCOL) -> dict[str, Any]:
    if not __debug__:
        raise GateError("optimized Python disables manifest assertions")
    if file_hash(path) != FROZEN_PROTOCOL_SHA256:
        raise GateError("frozen protocol bytes changed")
    p = json.loads(path.read_text())
    if p.get("schema") != PROTOCOL_SCHEMA or p.get("rank_admissible_now") is not False or p.get("candidate_calls_executed") != 0:
        raise GateError("protocol status/schema drift")
    pins = p["source_pins"]
    for stem in ("preflight", "coding_manifest", "coding_contract", "coding_engine",
                 "coding_validator", "coding_schema", "inventory_manifest", "agent_specs_index",
                 "campaign_analyzer", "budget_estimator"):
        source = ROOT / pins[stem + "_path"]
        observed = analyzer_hash(source) if stem == "campaign_analyzer" else file_hash(source)
        if not source.is_relative_to(ROOT) or observed != pins[stem + "_sha256"]:
            raise GateError("frozen source drift: " + stem)
    pre = json.loads((ROOT / pins["preflight_path"]).read_text())
    manifest = json.loads((ROOT / pins["coding_manifest_path"]).read_text())
    validator_spec = importlib.util.spec_from_file_location(
        "clawgauge_frozen_coding_validator", ROOT / pins["coding_validator_path"])
    if validator_spec is None or validator_spec.loader is None:
        raise GateError("Coding manifest validator unavailable")
    validator = importlib.util.module_from_spec(validator_spec)
    validator_spec.loader.exec_module(validator)
    try:
        validator.validate_manifest(manifest)
    except (AssertionError, ValueError, OSError, TypeError, KeyError) as exc:
        raise GateError("Coding case/grader tree drift: " + str(exc)) from exc
    expected_routes = [{"route": x["route"], "class": x["class"]} for x in pre["candidates"]]
    if p["routes"] != expected_routes or len({x["route"] for x in expected_routes}) != len(expected_routes):
        raise GateError("route/class roster drift")
    if p["baseline_route"] not in [x["route"] for x in expected_routes]:
        raise GateError("baseline absent")
    hypotheses = 2 * (len(expected_routes) - 1)
    expected_family = f"{len(expected_routes)-1} exact route-vs-baseline comparisons per endpoint; {hypotheses} co-primary hypotheses total; Holm across all {hypotheses}"
    expected_multiplicity = f"Holm step-down on task-cluster Student-t p across all {hypotheses} predeclared co-primary baseline hypotheses; unavailable comparisons consume their family slot and cannot be silently replaced"
    if p["statistics"].get("comparison_family") != expected_family or p["statistics"].get("multiplicity") != expected_multiplicity:
        raise GateError("multiplicity does not match route/endpoint-derived hypothesis family")
    inventory = json.loads((ROOT / pins["inventory_manifest_path"]).read_text())
    if inventory.get("schema") != INVENTORY_SCHEMA or inventory.get("calls_executed") != 0 or \
       inventory.get("rank_admissible") is not False or \
       inventory.get("status", {}).get("resolved_default_route") != p["baseline_route"] or \
       [x.get("route") for x in inventory.get("routes", [])] != [x["route"] for x in expected_routes]:
        raise GateError("exact inventory/baseline drift")
    for item in inventory["routes"]:
        if item.get("listed_count") != 1 or item.get("configured_available") is not True or \
           item.get("availability_semantics") != "catalog_or_config_only_not_provider_reachability" or \
           item.get("class") != next(x["class"] for x in expected_routes if x["route"] == item["route"]) or \
           not isinstance(item.get("context_window_tokens"), int) or item["context_window_tokens"] <= 0 or \
           item.get("declared_input") not in {"text", "text+image"} or \
           item.get("declared_image_input") != (item["declared_input"] == "text+image") or \
           item.get("local") is not (item.get("hosting_class") == "local") or \
           any(item.get("capability_evidence", {}).get(k) != "unverified_live_canary_required"
               for k in ("tools", "reasoning_high", "fast")):
            raise GateError("inventory overclaims availability or condition support")
        auth = item.get("auth", {})
        if set(auth) != {"provider", "effective_source_kind", "profile_store_present",
                         "profile_count", "profile_kind_counts", "environment_source_present",
                         "provider_config_source_present"} or \
           auth["provider"] != item["route"].split("/")[0] or \
           auth["effective_source_kind"] not in {"profiles", "env", "models.json", "none"} or \
           not isinstance(auth["profile_count"], int) or auth["profile_count"] < 0 or \
           set(auth["profile_kind_counts"]) != {"oauth", "token", "apiKey"} or \
           any(not isinstance(v, int) or v < 0 for v in auth["profile_kind_counts"].values()):
            raise GateError("inventory auth projection invalid")
    specs = json.loads((ROOT / pins["agent_specs_index_path"]).read_text())
    if specs.get("schema") != AGENT_SPECS_SCHEMA or specs.get("active") is not False or \
       specs.get("live_config_written") is not False or specs.get("route_count") != len(expected_routes) or \
       [x.get("route") for x in specs.get("specs", [])] != [x["route"] for x in expected_routes]:
        raise GateError("agent spec roster drift")
    namespaces = {k: set() for k in ("agent_id", "workspace", "session_namespace", "export_namespace")}
    spec_root = (ROOT / "resources/generalized-campaign-agent-specs").resolve()
    for entry in specs["specs"]:
        path = ROOT / entry["path"]
        if not path.resolve().is_relative_to(spec_root) or file_hash(path) != entry["sha256"]:
            raise GateError("agent spec bytes/path drift")
        spec = json.loads(path.read_text())
        route = entry["route"]
        if spec.get("schema") != AGENT_SPEC_SCHEMA or spec.get("active") is not False or \
           spec.get("route") != route or spec.get("no_model_substitution") is not True or \
           spec.get("fallback_allowed") is not False or spec.get("response_route_must_equal_primary") is not True:
            raise GateError("agent spec activation/route policy drift")
        agent = spec.get("openclaw_config_fragment", {}).get("agents", {}).get("entries", {})
        if list(agent) != [spec.get("agent_id")]:
            raise GateError("agent config identity drift")
        config = agent[spec["agent_id"]]
        if config.get("model") != {"primary": route, "fallbacks": []} or \
           config.get("workspace") != spec.get("workspace"):
            raise GateError("agent exact model/fallback/workspace drift")
        if set(spec.get("conditions", {})) != CONDITIONS or any(
                row.get("status") != "NQ" or row.get("unsupported_behavior") != "pre_model_NQ_zero_calls_no_emulation" or
                row.get("requested", {}).get("route") != route
                for row in spec["conditions"].values()) or \
           spec["conditions"]["no-tools"].get("supported_by_declarative_agent_config") is not False or \
           spec["conditions"]["no-tools"].get("config_overlay") is not None:
            raise GateError("condition matrix must fail closed until live canaries")
        for key in namespaces:
            value = spec.get(key)
            if not isinstance(value, str) or not value or value in namespaces[key]:
                raise GateError("duplicate or missing agent namespace: " + key)
            namespaces[key].add(value)
    source_tasks = {t["id"]: t for t in manifest["tasks"]}
    catalog = p["task_catalog"]
    if len(catalog) != len(source_tasks) or {t["id"] for t in catalog} != set(source_tasks):
        raise GateError("task catalog does not freeze exact manifest")
    for task in catalog:
        src = source_tasks[task["id"]]
        language = "typescript" if "typescript" in src["required_capabilities"] else "python"
        if task != {"id": src["id"], "surface": src["surface"], "language": language,
                    "timeout_seconds": src["timeout_seconds"], "task_sha256": digest(src),
                    "runtime_requirements": src["runtime_requirements"]}:
            raise GateError("task contract drift")
    strata = p["strata"]
    if len({s["id"] for s in strata}) != len(strata):
        raise GateError("duplicate stratum")
    py = {t["id"] for t in catalog if t["language"] == "python"}
    ts = {t["id"] for t in catalog if t["language"] == "typescript"}
    by = {s["id"]: s for s in strata}
    if set(by) != {"python-operational-screen", "python-reliability", "typescript-separate"} or \
       len(by["python-operational-screen"]["task_ids"]) != 3 or \
       set(by["python-operational-screen"]["task_ids"]) - py or \
       set(by["python-reliability"]["task_ids"]) != py or \
       set(by["typescript-separate"]["task_ids"]) != ts or \
       by["python-operational-screen"]["fresh_attempts_per_route_task"] != 1 or \
       any(by[k]["fresh_attempts_per_route_task"] < 3 for k in ("python-reliability", "typescript-separate")):
        raise GateError("stratum coverage/count drift")
    surfaces = {t["surface"] for t in catalog}
    for language, ids in (("python", py), ("typescript", ts)):
        rows = [t for t in catalog if t["id"] in ids]
        if len(rows) != len(surfaces) or {t["surface"] for t in rows} != surfaces:
            raise GateError(language + " is not one-card-per-surface")
    if p["budget_gate"] != {"state": "unresolved", "authorized_candidate_calls": 0,
                            "currency_cap": None, "token_cap": None, "per_cell_time_cap": None,
                            "activation_requires_explicit_budget": True}:
        raise GateError("budget gate drift")
    return p


def balanced_rows(n: int) -> list[list[int]]:
    """Williams-style balanced order; even n has n rows, odd n has 2n."""
    if n < 2:
        raise GateError("need at least two routes")
    first = [0] + [((k + 1) // 2 if k % 2 else n - k // 2)
                   for k in range(1, n)]
    rows = [[(x + shift) % n for x in first] for shift in range(n)]
    return rows if n % 2 == 0 else rows + [list(reversed(r)) for r in rows]


def build_plan(p: dict[str, Any], protocol_sha256: str = FROZEN_PROTOCOL_SHA256) -> dict[str, Any]:
    routes = [r["route"] for r in p["routes"]]
    rows = balanced_rows(len(routes))
    cells = []
    block_index = 0
    for stratum in p["strata"]:
        for task_id in stratum["task_ids"]:
            for attempt in range(1, stratum["fresh_attempts_per_route_task"] + 1):
                order = rows[block_index % len(rows)]
                for position, index in enumerate(order, 1):
                    route = routes[index]
                    route_token = sha(route.encode())[:12]
                    cell_id = ".".join((stratum["id"], task_id, f"a{attempt}", route_token))
                    cells.append({"sequence": len(cells) + 1, "block": block_index + 1,
                                  "cell_id": cell_id, "stratum": stratum["id"],
                                  "task_id": task_id, "attempt": attempt, "route": route,
                                  "position": position, "max_attempts": 1,
                                  "identity_namespace": sha(cell_id.encode())[:24],
                                  "preactivation": "NQ_precanary" if stratum["id"] == "typescript-separate" else "blocked_budget"})
                block_index += 1
    counts = {s["id"]: len(routes) * len(s["task_ids"]) * s["fresh_attempts_per_route_task"]
              for s in p["strata"]}
    return {"schema": PLAN_SCHEMA, "protocol_sha256": protocol_sha256,
            "status": "offline-preview-only", "rank_admissible": False,
            "budget_state": "unresolved", "routes": routes, "baseline_route": p["baseline_route"],
            "strata": [{"id": s["id"], "task_ids": s["task_ids"],
                        "fresh_attempts_per_route_task": s["fresh_attempts_per_route_task"]}
                       for s in p["strata"]], "counts": counts, "cells": cells}


def validate_plan(plan: dict[str, Any], p: dict[str, Any]) -> None:
    if plan != build_plan(p):
        raise GateError("plan tamper, selection, ordering, or count drift")


def plan_hash(plan: dict[str, Any]) -> str:
    return digest(plan)


class NonceLedger:
    """One-shot private issuance/consumption; no implicit retry or replay."""
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        private_path(root, directory=True)
        self.db = root / "nonces.sqlite3"
        if not self.db.exists():
            fd = os.open(self.db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        private_path(self.db, directory=False)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS nonces (cell_id TEXT PRIMARY KEY, plan_sha TEXT NOT NULL, nonce TEXT NOT NULL UNIQUE, consumed INTEGER NOT NULL DEFAULT 0)")
            conn.execute("CREATE TABLE IF NOT EXISTS identities (kind TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(kind,value))")

    def issue_test(self, plan: dict[str, Any], cell_id: str) -> str:
        if cell_id not in {c["cell_id"] for c in plan["cells"]}:
            raise GateError("cell not planned")
        nonce = secrets.token_hex(24)
        try:
            with closing(sqlite3.connect(self.db)) as conn, conn:
                conn.execute("INSERT INTO nonces(cell_id,plan_sha,nonce) VALUES (?,?,?)",
                             (cell_id, plan_hash(plan), nonce))
        except sqlite3.IntegrityError as exc:
            raise GateError("cell already issued") from exc
        return nonce

    def verify_and_consume_batch(self, plan: dict[str, Any], receipts: list[dict[str, Any]]) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for r in receipts:
                row = conn.execute("SELECT plan_sha,nonce,consumed FROM nonces WHERE cell_id=?",
                                   (r["cell_id"],)).fetchone()
                if row != (plan_hash(plan), r["nonce"], 0):
                    raise GateError("nonce unissued, mismatched, or replayed")
                conn.execute("UPDATE nonces SET consumed=1 WHERE cell_id=?", (r["cell_id"],))
                for kind in ("session_id", "workspace_id", "export_id", "verifier_id"):
                    value = r[kind]
                    if value is not None:
                        try:
                            conn.execute("INSERT INTO identities(kind,value) VALUES (?,?)", (kind, value))
                        except sqlite3.IntegrityError as exc:
                            raise GateError("identity reused across batches: " + kind) from exc


def sign_test_receipt(payload: dict[str, Any], key: bytes) -> dict[str, Any]:
    """Only for synthetic fixtures; never a production producer."""
    return {**payload, "mac": hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()}


def _evidence_json(root: Path, ref: dict[str, str], kind: str) -> dict[str, Any]:
    try:
        value = json.loads(safe_ref(root, ref).read_text())
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise GateError(kind + " evidence is not JSON") from exc
    if value.get("schema") != EVIDENCE_SCHEMA or value.get("kind") != kind or value.get("producer") not in {"trusted-host-observer", "independent-verifier"}:
        raise GateError(kind + " trusted producer/schema missing")
    return value


def validate_receipt(r: dict[str, Any], plan: dict[str, Any], p: dict[str, Any],
                     key: bytes, artifact_root: Path, *, synthetic_test_only: bool,
                     runtime_pins: dict[str, dict[str, str]] | None = None) -> bool:
    """Return structural operational admission; never make synthetic evidence rank-admissible."""
    validate_plan(plan, p)
    if set(r) != RECEIPT_FIELDS or r["schema"] != RECEIPT_SCHEMA:
        raise GateError("receipt shape/schema mismatch")
    if not isinstance(key, bytes) or len(key) < 32:
        raise GateError("host key missing")
    payload = {k: v for k, v in r.items() if k != "mac"}
    if not isinstance(r["mac"], str) or not hmac.compare_digest(r["mac"], hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()):
        raise GateError("receipt forged or tampered")
    by_cell = {c["cell_id"]: c for c in plan["cells"]}
    cell = by_cell.get(r["cell_id"])
    if cell is None or r["plan_sha256"] != plan_hash(plan) or any(r[k] != cell[k] for k in ("stratum", "task_id", "attempt", "route")):
        raise GateError("receipt cross-cell or plan swap")
    if not isinstance(r["nonce"], str) or not HEX48.fullmatch(r["nonce"]):
        raise GateError("invalid one-time nonce")
    if r["producer"] != ("synthetic-test-only" if synthetic_test_only else "trusted-host-observer"):
        raise GateError("producer tier mismatch")
    if r["status"] not in VALID_STATUSES or r["retry_count"] != 0 or r["fallback_used"] is not False:
        raise GateError("status/retry/fallback violation")
    if r["requested_route"] != cell["route"]:
        raise GateError("requested route mismatch")
    if r["status"] == "not_qualified":
        if r["resolved_route"] not in (None, cell["route"]) or r["response_route"] not in (None, cell["route"]):
            raise GateError("NQ route contradiction")
    elif r["resolved_route"] != cell["route"] or r["response_route"] != cell["route"]:
        raise GateError("requested/resolved/response route mismatch")
    if not isinstance(r["runtime"], str) or not r["runtime"] or not isinstance(r["runtime_version"], str) or not r["runtime_version"]:
        raise GateError("runtime identity missing")
    if not synthetic_test_only:
        if runtime_pins is None or runtime_pins.get(cell["route"]) != {"runtime": r["runtime"], "runtime_version": r["runtime_version"]}:
            raise GateError("exact runtime activation pin unresolved or mismatched")
        private_path(artifact_root, directory=True)
    evidence = r["evidence"]
    if not isinstance(evidence, dict) or not set(evidence).issubset(EVIDENCE_NAMES):
        raise GateError("evidence map invalid")
    for ref in evidence.values():
        safe_ref(artifact_root, ref)
    score = r["score"]
    if r["status"] == "not_qualified":
        if r["model_calls"] != 0 or score is not None or r["timed_out"] is not False or not r["nq_reason"]:
            raise GateError("NQ must be pre-model, null and explained")
        if set(evidence) - {"toolchain"}:
            raise GateError("NQ has post-model evidence")
        if r["stratum"] == "typescript-separate" and "toolchain" in evidence:
            canary = _evidence_json(artifact_root, evidence["toolchain"], "toolchain")
            if canary.get("passed") is True:
                raise GateError("passed TS canary mislabeled NQ")
        return False
    if r["status"] in {"verifier_error", "infrastructure_error"}:
        if r["score"] is not None or r["model_calls"] not in (0, 1) or r["timed_out"] is not False:
            raise GateError("error status must have null score and explicit call count")
        for kind in ("route", "toolchain", "cleanup", "verifier"):
            if kind in evidence:
                item = _evidence_json(artifact_root, evidence[kind], kind)
                if item.get("cell_id") != r["cell_id"] or item.get("nonce") != r["nonce"]:
                    raise GateError("error evidence cross-cell swap")
        return False
    if r["model_calls"] != 1 or r["nq_reason"] is not None or \
       any(not isinstance(r[k], str) or not r[k] for k in
           ("session_id", "workspace_id", "export_id", "verifier_id", "grader_identity")):
        raise GateError("fresh candidate/verifier identity or one-call contract missing")
    required = {"route", "toolchain", "cleanup", "verifier", "output", "export"}
    if not required.issubset(evidence):
        raise GateError("positive receipt lacks mandatory evidence")
    if r["output_sha256"] != evidence["output"]["sha256"] or r["export_sha256"] != evidence["export"]["sha256"] or \
       r["toolchain_canary_sha256"] != evidence["toolchain"]["sha256"] or \
       r["cleanup_sha256"] != evidence["cleanup"]["sha256"]:
        raise GateError("output/export/canary/cleanup hash binding mismatch")
    route_obs = _evidence_json(artifact_root, evidence["route"], "route")
    canary = _evidence_json(artifact_root, evidence["toolchain"], "toolchain")
    cleanup = _evidence_json(artifact_root, evidence["cleanup"], "cleanup")
    verifier = _evidence_json(artifact_root, evidence["verifier"], "verifier")
    for item in (route_obs, canary, cleanup, verifier):
        if item.get("cell_id") != r["cell_id"] or item.get("nonce") != r["nonce"]:
            raise GateError("evidence cross-cell/nonce swap")
    if route_obs["producer"] != "trusted-host-observer" or any(route_obs.get(k) != r[k] for k in
       ("requested_route", "resolved_route", "response_route", "runtime", "runtime_version",
        "fallback_used", "session_id", "workspace_id")):
        raise GateError("host route observation mismatch")
    task = next(t for t in p["task_catalog"] if t["id"] == r["task_id"])
    if canary["producer"] != "trusted-host-observer" or canary.get("observed_before_model") is not True or \
       canary.get("route") != r["route"] or canary.get("language") != task["language"] or \
       canary.get("passed") is not True or canary.get("offline_public_check_passed") is not True:
        raise GateError("toolchain canary not qualified before model")
    if task["language"] == "typescript":
        ts = p["toolchain_canaries"]["typescript"]
        exact = task["runtime_requirements"]
        if any(canary.get(k) != ts[k] for k in ("platform", "arch", "node_version")) or \
           canary.get("node_sha256") != exact["node_sha256"] or \
           canary.get("typescript_compiler_version") != exact["typescript"]["version"] or \
           canary.get("typescript_sha256") != exact["typescript"]["sha256"]:
            raise GateError("exact TypeScript toolchain mismatch")
        if task["id"] == "cd-dc-ts-package-exports" and canary.get("local_tsc_build_passed") is not True:
            raise GateError("package exports local tsc build missing")
    else:
        minimum = tuple(int(x) for x in task["runtime_requirements"]["python_minimum"].split("."))
        version = canary.get("python_version")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", version) or \
           tuple(int(x) for x in version.split(".")[:2]) < minimum:
            raise GateError("Python host interpreter mismatch")
    if cleanup["producer"] != "trusted-host-observer" or cleanup.get("complete") is not True or \
       cleanup.get("descendants_remaining") != 0 or cleanup.get("workspace_removed") is not True or \
       cleanup.get("verifier_removed") is not True:
        raise GateError("cleanup not complete")
    if verifier["producer"] != "independent-verifier" or verifier.get("verifier_id") != r["verifier_id"] or \
       verifier.get("grader_identity") != r["grader_identity"] or \
       verifier.get("separate_from_candidate") is not True or \
       verifier.get("export_sha256") != r["export_sha256"]:
        raise GateError("independent verifier/export binding missing")
    if r["status"] in QUALITY_STATUSES:
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1:
            raise GateError("quality score invalid")
        if "grade" not in evidence:
            raise GateError("quality receipt lacks grade")
        grade = _evidence_json(artifact_root, evidence["grade"], "grade")
        if grade["producer"] != "independent-verifier" or any(grade.get(k) != r[k] for k in
           ("cell_id", "nonce", "verifier_id", "grader_identity", "status", "score",
            "output_sha256", "export_sha256")):
            raise GateError("independent grade binding mismatch")
    elif score is not None or "grade" in evidence:
        raise GateError("uncompleted attempt cannot have quality score/grade")
    if r["status"] == "timeout":
        if r["timed_out"] is not True or r["timeout_phase"] != "candidate":
            raise GateError("candidate timeout observation missing")
    elif r["timed_out"] is not False or r["timeout_phase"] is not None:
        raise GateError("timeout mislabeled")
    return r["status"] in RUNNABLE_STATUSES


def _beta_cf(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta function."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d, h = 1.0, 1.0 - qab * x / qap, 1.0
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, 201):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def _regularized_beta(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) +
                     a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_cf(a, b, x) / a
    return 1.0 - front * _beta_cf(b, a, 1.0 - x) / b


def _cluster_stats(deltas: list[float], margin: float) -> dict[str, Any]:
    """Task-cluster t inference plus exact sign-flip sensitivity; six tasks are low precision."""
    n = len(deltas)
    if n < 2:
        return {"estimate": None, "ci95": None, "sign_flip_p": None,
                "decision_margin": margin, "precision": "insufficient_clusters"}
    mean = sum(deltas) / n
    variance = sum((x - mean) ** 2 for x in deltas) / (n - 1)
    # Predeclared conservative small-n t critical; n>31 uses asymptotic 1.96.
    critical = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571,
                7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262, 11: 2.228,
                12: 2.201, 13: 2.179, 14: 2.160, 15: 2.145, 16: 2.131,
                17: 2.120, 18: 2.110, 19: 2.101, 20: 2.093,
                21: 2.086, 22: 2.080, 23: 2.074, 24: 2.069,
                25: 2.064, 26: 2.060, 27: 2.056, 28: 2.052,
                29: 2.048, 30: 2.045, 31: 2.042}.get(n, 1.96)
    half = critical * math.sqrt(variance / n)
    ci = [max(-1.0, mean - half), min(1.0, mean + half)]
    observed = abs(sum(deltas))
    extremes = sum(abs(sum(s * x for s, x in zip(signs, deltas))) >= observed - 1e-12
                   for signs in itertools.product((-1, 1), repeat=n))
    pval = extremes / (2 ** n)
    if variance == 0:
        t_p = 1.0 if mean == 0 else None  # Degenerate task variance cannot support t inference.
    else:
        t_stat = abs(mean) / math.sqrt(variance / n)
        t_p = _regularized_beta((n - 1) / 2, 0.5,
                                (n - 1) / ((n - 1) + t_stat * t_stat))
    return {"estimate": round(mean, 6), "ci95": [round(x, 6) for x in ci],
            "student_t_p": round(t_p, 10) if t_p is not None else None,
            "sign_flip_p": round(pval, 8), "decision_margin": margin,
            "precision": "six-task-cluster-small-n" if n <= 6 else "task-cluster"}


def holm(pvalues: list[float | None]) -> list[float | None]:
    """All predeclared hypotheses count; unavailable entries stay unavailable."""
    m = len(pvalues)
    ordered = sorted((p, i) for i, p in enumerate(pvalues) if p is not None)
    out: list[float | None] = [None] * m
    floor = 0.0
    for rank, (p, i) in enumerate(ordered):
        floor = max(floor, min(1.0, (m - rank) * p))
        out[i] = round(floor, 8)
    return out


def analyze(plan: dict[str, Any], p: dict[str, Any], receipts: list[dict[str, Any]],
            key: bytes, artifact_root: Path, *, synthetic_test_only: bool,
            ledger: NonceLedger | None = None,
            runtime_pins: dict[str, dict[str, str]] | None = None,
            selected_routes: list[str] | None = None) -> dict[str, Any]:
    validate_plan(plan, p)
    by_cell: dict[str, dict[str, Any]] = {}
    identities = {k: set() for k in ("nonce", "session_id", "workspace_id", "export_id", "verifier_id")}
    operational: dict[str, bool] = {}
    for r in receipts:
        op = validate_receipt(r, plan, p, key, artifact_root,
                              synthetic_test_only=synthetic_test_only, runtime_pins=runtime_pins)
        if r["cell_id"] in by_cell:
            raise GateError("duplicate cell receipt")
        for k in identities:
            val = r[k]
            if val is not None:
                if val in identities[k]:
                    raise GateError("duplicate identity or nonce: " + k)
                identities[k].add(val)
        by_cell[r["cell_id"]] = r
        operational[r["cell_id"]] = op
    screen = next(s for s in p["strata"] if s["id"] == "python-operational-screen")
    eligible = [route["route"] for route in p["routes"] if any(
        operational.get(c["cell_id"], False) for c in plan["cells"]
        if c["stratum"] == screen["id"] and c["route"] == route["route"])]
    if selected_routes is not None and selected_routes != eligible:
        raise GateError("selected-survivor bias: every operationally admitted route must proceed")
    # This is a dry eligibility diagnostic. Synthetic receipts never make a route live-qualified.
    reliability = next(s for s in p["strata"] if s["id"] == "python-reliability")
    task_ids = reliability["task_ids"]
    attempts = reliability["fresh_attempts_per_route_task"]
    by_key = {(r["stratum"], r["task_id"], r["attempt"], r["route"]): r for r in receipts}
    route_results = {}
    for route in plan["routes"]:
        task_results = {}
        for task in task_ids:
            records = [by_key.get((reliability["id"], task, a, route))
                       for a in range(1, attempts + 1)]
            counts = Counter(r["status"] if r else "missing" for r in records)
            runnable = [r for r in records if r and r["status"] in RUNNABLE_STATUSES]
            quality = [r["score"] for r in runnable if r["status"] in QUALITY_STATUSES]
            task_results[task] = {"status_counts": dict(sorted(counts.items())),
                                  "runnable_attempts": len(runnable),
                                  "scorable_completions": len(quality),
                                  "completion_rate": round(len(quality) / len(runnable), 6) if runnable else None,
                                  "quality_conditional_mean": round(sum(quality) / len(quality), 6) if quality else None,
                                  "full_attempt_coverage": len(runnable) == attempts,
                                  "descriptive_only": True, "rank_eligible": False}
        route_results[route] = task_results
    comparisons = []
    baseline = p["baseline_route"]
    margins = p["statistics"]["minimum_decision_relevant_effect"]
    for endpoint in ("completion", "quality"):
        for route in plan["routes"]:
            if route == baseline:
                continue
            task_deltas = []
            matched_attempts = 0
            matched_quality = 0
            full = True
            for task in task_ids:
                values = []
                for a in range(1, attempts + 1):
                    x = by_key.get((reliability["id"], task, a, route))
                    b = by_key.get((reliability["id"], task, a, baseline))
                    if not x or not b or x["status"] not in RUNNABLE_STATUSES or b["status"] not in RUNNABLE_STATUSES:
                        full = False
                        continue
                    matched_attempts += 1 if endpoint == "completion" else 0
                    both_quality = x["status"] in QUALITY_STATUSES and b["status"] in QUALITY_STATUSES
                    if both_quality:
                        matched_quality += 1 if endpoint == "quality" else 0
                    if endpoint == "quality" and not both_quality:
                        full = False
                        continue
                    values.append(((1 if x["status"] in QUALITY_STATUSES else 0) -
                                   (1 if b["status"] in QUALITY_STATUSES else 0))
                                  if endpoint == "completion" else x["score"] - b["score"])
                if len(values) != attempts:
                    full = False
                else:
                    task_deltas.append(sum(values) / attempts)
            margin = margins["completion_absolute_probability" if endpoint == "completion" else "quality_normalized_score"]
            stats = _cluster_stats(task_deltas, margin) if full and len(task_deltas) == len(task_ids) else None
            comparisons.append({"endpoint": endpoint, "route": route, "baseline": baseline,
                                "planned_matched_attempts": len(task_ids) * attempts,
                                "matched_runnable_attempts": matched_attempts if endpoint == "completion" else None,
                                "matched_both_completed": matched_quality if endpoint == "quality" else None,
                                "full_matched_intersection": full and len(task_deltas) == len(task_ids),
                                "cluster_statistics": stats, "holm_adjusted_p": None,
                                "rank_admissible": False, "decision": "withheld"})
    adjusted = holm([c["cluster_statistics"]["student_t_p"] if c["cluster_statistics"] else None
                     for c in comparisons])
    for c, ap in zip(comparisons, adjusted):
        c["holm_adjusted_p"] = ap
        # Even complete synthetic receipts cannot yield a rank. Live activation is unresolved.
        if ap is not None and c["cluster_statistics"]:
            ci = c["cluster_statistics"]["ci95"]
            margin = c["cluster_statistics"]["decision_margin"]
            c["decision_relevant_positive"] = ap <= 0.05 and ci[0] > margin
            c["decision_relevant_negative"] = ap <= 0.05 and ci[1] < -margin
            c["decision_if_fully_activated"] = ("positive" if c["decision_relevant_positive"] else
                                               "negative" if c["decision_relevant_negative"] else
                                               "effect_unresolved")
            c["decision"] = ("descriptive_only_synthetic_or_activation_blocked"
                             if synthetic_test_only or p["budget_gate"]["state"] != "resolved"
                             else c["decision_if_fully_activated"])
    if ledger is not None:
        ledger.verify_and_consume_batch(plan, receipts)
    return {"schema": ANALYSIS_SCHEMA, "plan_sha256": plan_hash(plan),
            "protocol_sha256": FROZEN_PROTOCOL_SHA256,
            "evidence_tier": "synthetic-test-only" if synthetic_test_only else "contract-checked-not-activated",
            "rank_admissible": False, "candidate_calls_executed_by_this_tool": 0,
            "cells_planned": len(plan["cells"]), "cells_observed": len(receipts),
            "counts_by_stratum": plan["counts"], "screen_operational_routes_hypothetical": eligible,
            "route_task_results": route_results, "baseline_comparisons": comparisons,
            "system_fit_aggregation": "excluded", "longitudinal_aggregation": "excluded",
            "activation_blockers": p["activation_blockers"],
            "budget_gate": p["budget_gate"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("validate", "schedule", "analyze"))
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--receipts", type=Path)
    ap.add_argument("--artifacts", type=Path)
    ap.add_argument("--key-file", type=Path)
    ap.add_argument("--ledger-dir", type=Path)
    ap.add_argument("--synthetic-test-only", action="store_true")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--overwrite", action="store_true", help="deliberately replace an existing report")
    args = ap.parse_args()
    try:
        p = load_protocol()
        plan = build_plan(p)
        if args.plan:
            validate_plan(json.loads(args.plan.read_text()), p)
        if args.action == "validate":
            result = {"schema": "clawgauge.generalized-campaign-validation.v1",
                      "valid": True, "protocol_sha256": FROZEN_PROTOCOL_SHA256,
                      "plan_sha256": plan_hash(plan), "source_pins": p["source_pins"],
                      "route_count": len(plan["routes"]), "task_count": len(p["task_catalog"]),
                      "counts_by_stratum": plan["counts"], "cells_planned": len(plan["cells"]),
                      "candidate_calls_executed": 0, "rank_admissible": False,
                      "budget_gate": p["budget_gate"], "activation_blockers": p["activation_blockers"]}
        elif args.action == "schedule":
            result = plan
        else:
            if not all((args.receipts, args.artifacts, args.key_file)):
                raise GateError("analyze requires receipts, artifacts, and key file")
            if not args.synthetic_test_only:
                if args.ledger_dir is None:
                    raise GateError("production receipt analysis requires private nonce ledger")
                private_path(args.key_file, directory=False)
                private_path(args.artifacts, directory=True)
                raise GateError("production activation blocked: budget and trusted observer/runtime pins unresolved")
            key = args.key_file.read_bytes()
            rows = json.loads(args.receipts.read_text())
            if not isinstance(rows, list):
                raise GateError("receipts must be an array")
            ledger = NonceLedger(args.ledger_dir) if args.ledger_dir else None
            result = analyze(plan, p, rows, key, args.artifacts,
                             synthetic_test_only=True, ledger=ledger)
        output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("w" if args.overwrite else "x", encoding="utf-8") as report:
                report.write(output)
        else:
            print(output, end="")
        return 0
    except (GateError, OSError, KeyError, TypeError, ValueError) as exc:
        ap.exit(2, "blocked: " + str(exc) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
