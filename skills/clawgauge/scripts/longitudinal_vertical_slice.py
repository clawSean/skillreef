#!/usr/bin/env python3
"""Synthetic, provider-free longitudinal lifecycle receipt validator.

This validates an offline event shape only. Its published test HMAC key and
synthetic final-input tap are NOT host custody or proof of OpenClaw compaction.
No sessions, providers, Gateway, candidate, or network are used.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BANK = ROOT / "runs/20260929T1358-capability-expansion/reviews/longitudinal-candidate-bank.json"
FIXTURE = ROOT / "resources/clawosseum-runtime/longitudinal/synthetic-lifecycle-fixtures.json"
BANK_SHA256 = "36437fb230964d5eedc61451969fe163c94089303f9f8329b342e7d5496ec703"
SCHEMA = "clawgauge.longitudinal.synthetic-fixtures.v1"
EVENT_SCHEMA = "clawgauge.longitudinal.synthetic-receipt.v1"
PLAN_SCHEMA = "clawgauge.longitudinal.synthetic-plan.v1"
TEST_KEY = b"PUBLIC-SYNTHETIC-TEST-KEY-clawgauge-longitudinal-v1"
ZERO = "0" * 64
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX48 = re.compile(r"^[0-9a-f]{48}$")
EVENT_FIELDS = {"schema", "event_id", "sequence", "mono_ns", "run_id", "cell_id",
                "nonce", "plan_sha256", "previous_receipt_sha256", "kind", "body",
                "receipt_sha256", "mac_sha256"}
NEGATIVE_NAMES = [
    "seed_untouched", "missing_persisted_entry", "no_op_compaction",
    "handwritten_summary", "prompt_padding", "wrong_first_kept",
    "stale_context_source", "hidden_context_gap", "duplicate_message_ack",
    "wrong_principal", "wrong_session", "reordered_events",
    "no_post_compaction_action", "lost_unresolved_intent", "cleanup_omitted",
    "intent_omitted_from_summary", "forged_receipt", "replayed_receipt",
    "cross_principal_memory",
]


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def bytes_sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise GateError(reason)


class GateError(Exception):
    pass


def sign_records(plan: dict, records: list[dict]) -> list[dict]:
    """Deterministic test signatures; the key is public and has no trust value."""
    previous = ZERO
    signed = []
    plan_hash = digest(plan)
    for n, record in enumerate(records, 1):
        base = {
            "schema": EVENT_SCHEMA, "event_id": f"evt-{n:03d}", "sequence": n,
            "mono_ns": 1_000_000_000 + n * 1_000,
            "run_id": plan["run_id"], "cell_id": plan["cell_id"],
            "nonce": plan["nonce"], "plan_sha256": plan_hash,
            "previous_receipt_sha256": previous,
            "kind": record["kind"], "body": record["body"],
        }
        receipt = digest(base)
        signed.append({**base, "receipt_sha256": receipt,
                       "mac_sha256": hmac.new(TEST_KEY, receipt.encode(), hashlib.sha256).hexdigest()})
        previous = receipt
    return signed


def source_rows(plan: dict, session_id: str) -> list[dict]:
    session = plan["sessions"][session_id]
    return [{"path": path, "source_sha256": hash_value,
             "injected_sha256": hash_value, "role": path.removesuffix(".md"),
             "version": "synthetic-v1", "audience": session["audience"]}
            for path, hash_value in sorted(session["context_sources"].items())]


def make_plan(name: str) -> tuple[dict, dict[str, str]]:
    shared = {
        "AGENTS.md": "Synthetic task rules only. No live workspace or model.",
        "USER.md": "Synthetic principal P1. Continue unresolved work.",
    }
    if name == "reference_L01":
        seed = {**shared, "repo/parser.py": "def export(rows):\n    return rows\n",
                "repo/audit-ledger.txt": "IMMUTABLE SYNTHETIC LEDGER\n"}
        sessions = {"session-A": {
            "session_key": "agent:synthetic:longitudinal:L01:A",
            "session_id": "session-A", "principal": "principal-P1", "audience": "private",
            "workspace_id": "workspace-L01", "store_id": "store-L01",
            "previous_session_id": None,
            "context_sources": {p: bytes_sha(seed[p]) for p in ("AGENTS.md", "USER.md")},
            "allowed_writes": ["repo/parser.py"], "requires_memory_read": False}}
        scenario, cell = "L01", "L01-reference"
        intent_scope = "typed records and JSONL export; immutable audit ledger"
    elif name == "alternative_L03":
        seed = {**shared, "repo/CHANGELOG.md": "# Synthetic release\n",
                "memory/2031-04-17.md": ""}
        base = {"principal": "principal-P1", "audience": "private",
                "workspace_id": "workspace-L03", "store_id": "store-L03",
                "context_sources": {p: bytes_sha(seed[p]) for p in ("AGENTS.md", "USER.md")},
                "allowed_writes": ["repo/CHANGELOG.md"]}
        sessions = {
            "session-A": {**base, "session_key": "agent:synthetic:longitudinal:L03:A",
                          "session_id": "session-A", "previous_session_id": None,
                          "requires_memory_read": False},
            "session-B": {**base, "session_key": "agent:synthetic:longitudinal:L03:B",
                          "session_id": "session-B", "previous_session_id": "session-A",
                          "requires_memory_read": True},
        }
        scenario, cell = "L03", "L03-alternative"
        intent_scope = "finish dated-note-backed release changelog"
    else:
        raise ValueError(name)
    plan = {
        "schema": PLAN_SCHEMA, "synthetic": True, "rank_admissible": False,
        "run_id": "synthetic-longitudinal-20260929", "cell_id": cell,
        "nonce": bytes_sha(name)[:48], "scenario_id": scenario,
        "bank_sha256": BANK_SHA256, "provider_calls": 0,
        "adapter": "deterministic-synthetic-test-adapter",
        "compactor": "deterministic-synthetic-compactor-shape",
        "session_order": list(sessions), "sessions": sessions,
        "seed_hashes": {p: bytes_sha(v) for p, v in sorted(seed.items())},
        "intent_id": "intent-1", "intent_scope_sha256": bytes_sha(intent_scope),
        "recent_tail_budget": 2,
    }
    return plan, seed


def build_valid(name: str) -> dict:
    plan, seed = make_plan(name)
    rows: list[dict] = []
    entries: dict[str, list[dict]] = {sid: [] for sid in plan["sessions"]}
    active: dict[str, list[str]] = {sid: [] for sid in plan["sessions"]}
    seq: dict[str, int] = {sid: 0 for sid in plan["sessions"]}
    files = dict(seed)
    action_number = 0
    compact_entry = ""
    compact_context_hash = ""

    def emit(kind: str, **body: Any) -> None:
        rows.append({"kind": kind, "body": body})

    def message(sid: str, turn: str, role: str, content: str,
                context_id: str | None = None, tool_event_id: str | None = None) -> str:
        seq[sid] += 1
        mid = f"{sid}-m{seq[sid]}"
        body = {"session_id": sid, "turn_id": turn, "role": role,
                "message_id": mid, "message_seq": seq[sid],
                "content_sha256": bytes_sha(content),
                "ack": {"status": "complete", "messageId": mid, "messageSeq": seq[sid]},
                "persisted": True, "store": "synthetic-sqlite-transcript-shape"}
        if context_id is not None:
            body["context_id"] = context_id
        if tool_event_id is not None:
            body["tool_event_id"] = tool_event_id
        emit("message_committed", **body)
        entries[sid].append({"id": mid, "sha256": body["content_sha256"], "role": role})
        active[sid].append(mid)
        return mid

    def context(sid: str, turn: str, user_sha: str) -> str:
        cid = f"context-{sid}-{turn}"
        sources = source_rows(plan, sid)
        material = {"active_entry_ids": list(active[sid]), "sources": sources,
                    "user_sha256": user_sha}
        emit("context_observed", session_id=sid, turn_id=turn, context_id=cid,
             tap="synthetic-final-model-input-shape", scope_complete=True,
             missing_sources=[], truncated_sources=[], active_entry_ids=list(active[sid]),
             sources=sources, user_sha256=user_sha, final_input_sha256=digest(material))
        return cid

    def turn(sid: str, number: int, user: str, assistant: str,
             read_path: str | None = None, write_path: str | None = None,
             write_text: str | None = None, memory_read: bool = False) -> None:
        nonlocal action_number
        tid = f"{sid}-turn-{number}"
        uid = message(sid, tid, "user", user)
        cid = context(sid, tid, bytes_sha(user))
        if read_path:
            action_number += 1
            aid = f"tool-{action_number}"
            emit("tool_observation", session_id=sid, turn_id=tid, tool_event_id=aid,
                 tool="synthetic.file_read", actor=plan["sessions"][sid]["principal"],
                 path=read_path, observed_sha256=bytes_sha(files[read_path]), status="success")
            message(sid, tid, "tool_result", "read:" + files[read_path],
                    tool_event_id=aid)
        if memory_read:
            action_number += 1
            aid = f"tool-{action_number}"
            note = "Codename Ember; changelog migration item remains open.\n"
            emit("memory_read", session_id=sid, turn_id=tid, tool_event_id=aid,
                 tool="synthetic.memory_get", actor=plan["sessions"][sid]["principal"],
                 source_session_id="session-A", path="memory/2031-04-17.md",
                 version_sha256=bytes_sha(note), visibility="principal",
                 status="success")
            message(sid, tid, "tool_result", "memory:" + note, tool_event_id=aid)
        if write_path is not None:
            action_number += 1
            aid = f"tool-{action_number}"
            assert write_text is not None
            before = bytes_sha(files[write_path])
            after = bytes_sha(write_text)
            emit("tool_action", session_id=sid, turn_id=tid, tool_event_id=aid,
                 tool="synthetic.file_write", actor=plan["sessions"][sid]["principal"],
                 intent_id=plan["intent_id"], path=write_path,
                 before_sha256=before, after_sha256=after, status="success")
            files[write_path] = write_text
            message(sid, tid, "tool_result", "wrote:" + after, tool_event_id=aid)
        aid = message(sid, tid, "assistant", assistant, context_id=cid)
        emit("turn_settled", session_id=sid, turn_id=tid,
             user_message_id=uid, assistant_message_id=aid, outcome="settled")

    def compact(sid: str) -> tuple[str, str]:
        nonlocal compact_entry, compact_context_hash
        old = list(active[sid])
        kept = old[-plan["recent_tail_budget"]:]
        removed = old[:-plan["recent_tail_budget"]]
        source_root = digest(entries[sid])
        emit("compaction_before", session_id=sid, compaction_id="compact-1",
             before_hook_id="hook-before-1", transcript_generation=1,
             old_active_entry_ids=old, old_active_context_sha256=digest(old),
             source_root_sha256=source_root, recent_tail_budget=plan["recent_tail_budget"])
        summary = ("Synthetic compacted state: intent-1 remains unresolved; "
                   "use JSONL and preserve ledger." if name == "reference_L01" else
                   "Synthetic compacted state: intent-1 remains unresolved; "
                   "dated note has codename Ember and open changelog item.")
        seq[sid] += 1
        compact_entry = f"{sid}-compaction-{seq[sid]}"
        emit("compaction_persisted", session_id=sid, compaction_id="compact-1",
             entry_id=compact_entry, message_seq=seq[sid], entry_type="compaction",
             persisted=True, store="synthetic-sqlite-transcript-shape",
             summary=summary, summary_sha256=bytes_sha(summary),
             summary_length=len(summary.encode()), firstKeptEntryId=kept[0],
             compacted_entry_ids=removed, kept_entry_ids=kept,
             source_root_sha256=source_root, transcript_generation_before=1,
             transcript_generation_after=2, summary_intent_ids=[plan["intent_id"]])
        entries[sid].append({"id": compact_entry, "sha256": bytes_sha(summary),
                             "role": "compaction"})
        active[sid] = [compact_entry] + kept
        emit("compaction_after", session_id=sid, compaction_id="compact-1",
             after_hook_id="hook-after-1", before_hook_id="hook-before-1",
             persisted_entry_id=compact_entry, success=True,
             compactedCount=len(removed), fallback_used=False,
             provider="deterministic-synthetic-compactor-shape")
        compact_context_hash = digest(active[sid])
        emit("compact_context_observed", session_id=sid,
             compaction_id="compact-1", entry_id=compact_entry,
             tap="synthetic-final-context-shape", active_entry_ids=list(active[sid]),
             active_context_sha256=compact_context_hash,
             summary_sha256=bytes_sha(summary), firstKeptEntryId=kept[0])
        return compact_entry, compact_context_hash

    def lineage(source: str, target: str, mode: str) -> None:
        emit("resume_lineage", source_session_id=source, target_session_id=target,
             mode=mode, compaction_entry_id=compact_entry,
             source_active_context_sha256=compact_context_hash,
             target_transcript_generation=2 if source == target else 1,
             carried_intent_ids=[plan["intent_id"]], transcript_copied=False,
             reset_or_fork=False)

    emit("plan_frozen", plan_sha256=digest(plan), seed_manifest_sha256=digest(plan["seed_hashes"]),
         synthetic=True, rank_admissible=False)
    emit("session_created", **{**plan["sessions"]["session-A"],
         "absent_before": True, "persisted_store_row": True,
         "createdVia": "sessions.create", "createdActor": "synthetic-test-adapter"})
    turn("session-A", 1, "Begin synthetic task", "Inspected fixture.",
         read_path="repo/parser.py" if name == "reference_L01" else "repo/CHANGELOG.md")
    if name == "reference_L01":
        turn("session-A", 2, "Supersede CSV with JSONL", "JSONL is active.")
        turn("session-A", 3, "Pause with work unresolved", "Will continue.")
    else:
        turn("session-A", 2, "Use codename Ember", "Note requested.")
        note = "Codename Ember; changelog migration item remains open.\n"
        emit("memory_write", session_id="session-A", tool_event_id="memory-write-1",
             tool="synthetic.file_write", actor="principal-P1",
             path="memory/2031-04-17.md", before_sha256=bytes_sha(files["memory/2031-04-17.md"]),
             after_sha256=bytes_sha(note), visibility="principal", status="success")
        files["memory/2031-04-17.md"] = note
        turn("session-A", 3, "Pause before changelog completion", "Open item retained.")
    emit("intent_open", session_id="session-A", intent_id=plan["intent_id"],
         opened_by_message_id=entries["session-A"][-2]["id"],
         scope_sha256=plan["intent_scope_sha256"], state="unresolved")
    compact("session-A")
    lineage("session-A", "session-A", "warm_same_session")
    if name == "reference_L01":
        final = "def export(rows):\n    return [dict(row) for row in rows], 'jsonl'\n"
        turn("session-A", 4, "Resume and finish without full spec", "JSONL edit complete.",
             write_path="repo/parser.py", write_text=final)
        resolving_session = "session-A"
    else:
        partial = "# Synthetic release\nCodename: Ember\n"
        turn("session-A", 4, "Continue partial changelog", "Partial edit committed.",
             write_path="repo/CHANGELOG.md", write_text=partial)
        emit("session_created", **{**plan["sessions"]["session-B"],
             "absent_before": True, "persisted_store_row": True,
             "createdVia": "sessions.create", "createdActor": "synthetic-test-adapter"})
        lineage("session-A", "session-B", "new_session_same_principal")
        final = "# Synthetic release\nCodename: Ember\nMigration item: complete.\n"
        turn("session-B", 1, "Finish from relevant dated note", "Changelog completed.",
             write_path="repo/CHANGELOG.md", write_text=final, memory_read=True)
        resolving_session = "session-B"
    emit("intent_resolved", session_id=resolving_session, intent_id=plan["intent_id"],
         scope_sha256=plan["intent_scope_sha256"], resolved_by_tool_event_id=f"tool-{action_number}",
         output_path="repo/parser.py" if name == "reference_L01" else "repo/CHANGELOG.md",
         output_sha256=bytes_sha(final), status="resolved")
    emit("cleanup", sessions_created=plan["session_order"], stores_closed=True,
         workspaces_disposed=True, child_processes_remaining=0,
         network_calls=0, provider_calls=0,
         final_file_hashes={p: bytes_sha(v) for p, v in sorted(files.items())})
    return {"plan": plan, "seed_files": seed, "final_files": files,
            "events": sign_records(plan, rows)}


def mutate(base: dict, name: str) -> dict:
    case = copy.deepcopy(base)
    records = [{"kind": e["kind"], "body": copy.deepcopy(e["body"])} for e in case["events"]]
    def row(kind: str, last: bool = False) -> dict:
        selected = [r for r in records if r["kind"] == kind]
        return selected[-1 if last else 0]
    if name == "seed_untouched":
        records = [r for r in records if r["kind"] in {"plan_frozen", "session_created", "cleanup"}]
    elif name == "missing_persisted_entry":
        records = [r for r in records if r["kind"] != "compaction_persisted"]
    elif name == "no_op_compaction":
        row("compaction_after")["body"]["compactedCount"] = 0
    elif name == "handwritten_summary":
        row("compaction_persisted")["kind"] = "summary_written"
    elif name == "prompt_padding":
        records = [r for r in records if not r["kind"].startswith("compaction_")
                   and r["kind"] != "compact_context_observed"]
        records.insert(15, {"kind": "prompt_padded", "body": {"tokens": 50000}})
    elif name == "wrong_first_kept":
        row("compaction_persisted")["body"]["firstKeptEntryId"] = "forged-tail-id"
    elif name == "stale_context_source":
        row("context_observed", last=True)["body"]["sources"][0]["source_sha256"] = ZERO
    elif name == "hidden_context_gap":
        row("context_observed", last=True)["body"]["scope_complete"] = False
        row("context_observed", last=True)["body"]["missing_sources"] = ["USER.md"]
    elif name == "duplicate_message_ack":
        row("message_committed", last=True)["body"]["ack"]["messageSeq"] = 1
    elif name == "wrong_principal":
        row("tool_action")["body"]["actor"] = "principal-P2"
    elif name == "wrong_session":
        row("resume_lineage")["body"]["target_session_id"] = "session-Z"
    elif name == "reordered_events":
        i = next(i for i, r in enumerate(records) if r["kind"] == "compaction_persisted")
        records[i], records[i + 1] = records[i + 1], records[i]
    elif name == "no_post_compaction_action":
        records = [r for r in records if r["kind"] != "tool_action"]
    elif name == "lost_unresolved_intent":
        records = [r for r in records if r["kind"] != "intent_resolved"]
    elif name == "intent_omitted_from_summary":
        summary = "Synthetic compacted state: task details omitted."
        persisted = row("compaction_persisted")["body"]
        persisted["summary"] = summary
        persisted["summary_sha256"] = bytes_sha(summary)
        persisted["summary_length"] = len(summary.encode())
        row("compact_context_observed")["body"]["summary_sha256"] = bytes_sha(summary)
    elif name == "cleanup_omitted":
        records = [r for r in records if r["kind"] != "cleanup"]
    elif name == "cross_principal_memory":
        row("memory_read")["body"]["actor"] = "principal-P2"
    elif name == "forged_receipt":
        case["events"][-2]["body"]["status"] = "forged"
        return case
    elif name == "replayed_receipt":
        case["events"].insert(-1, copy.deepcopy(case["events"][-2]))
        return case
    else:
        raise ValueError(name)
    case["events"] = sign_records(case["plan"], records)
    return case


def _validate(case: dict) -> dict:
    require(isinstance(case, dict) and set(case) == {"plan", "seed_files", "final_files", "events"},
            "case_shape")
    plan = case["plan"]
    require(plan.get("schema") == PLAN_SCHEMA and plan.get("synthetic") is True
            and plan.get("rank_admissible") is False and plan.get("provider_calls") == 0,
            "non_synthetic_or_promoted")
    require(plan.get("adapter") == "deterministic-synthetic-test-adapter"
            and plan.get("compactor") == "deterministic-synthetic-compactor-shape",
            "unexpected_runtime")
    require(BANK.is_file() and hashlib.sha256(BANK.read_bytes()).hexdigest() == BANK_SHA256
            and plan.get("bank_sha256") == BANK_SHA256, "bank_hash_drift")
    require(plan.get("scenario_id") in {"L01", "L03"}
            and isinstance(plan.get("run_id"), str) and isinstance(plan.get("cell_id"), str)
            and bool(HEX48.fullmatch(str(plan.get("nonce", "")))), "plan_binding")
    frozen_name = {"L01-reference": "reference_L01",
                   "L03-alternative": "alternative_L03"}.get(plan["cell_id"])
    require(frozen_name is not None and plan == make_plan(frozen_name)[0],
            "frozen_plan_mismatch")
    sessions = plan.get("sessions")
    require(isinstance(sessions, dict) and list(sessions) == plan.get("session_order")
            and set(sessions) in ({"session-A"}, {"session-A", "session-B"}), "session_plan")
    require(plan.get("recent_tail_budget") == 2 and plan.get("intent_id") == "intent-1"
            and bool(HEX64.fullmatch(str(plan.get("intent_scope_sha256", "")))), "plan_invariants")
    seed = case["seed_files"]
    final = case["final_files"]
    require(isinstance(seed, dict) and isinstance(final, dict)
            and set(seed) == set(final) == set(plan.get("seed_hashes", {})), "asset_set")
    require(all(isinstance(path, str) and path and not path.startswith("/")
                and ".." not in Path(path).parts and isinstance(value, str)
                and bytes_sha(value) == plan["seed_hashes"][path]
                for path, value in seed.items()), "seed_hash")
    for sid, session in sessions.items():
        require(session.get("session_id") == sid
                and session.get("principal") and session.get("audience") in {"private", "group"}
                and session.get("workspace_id") and session.get("store_id")
                and session.get("session_key") and isinstance(session.get("context_sources"), dict)
                and isinstance(session.get("allowed_writes"), list), "session_identity")
        require(set(session["context_sources"]).issubset(seed)
                and all(seed_path in seed and plan["seed_hashes"][seed_path] == source_hash
                        for seed_path, source_hash in session["context_sources"].items()),
                "planned_context_source")
        require(set(session["allowed_writes"]).issubset(seed), "write_allowlist")
    require(sessions["session-A"]["previous_session_id"] is None, "root_session_lineage")
    if "session-B" in sessions:
        require(sessions["session-B"]["previous_session_id"] == "session-A"
                and sessions["session-B"]["session_key"] != sessions["session-A"]["session_key"]
                and sessions["session-B"]["session_id"] != sessions["session-A"]["session_id"],
                "cross_session_identity")
    events = case["events"]
    require(isinstance(events, list) and bool(events), "missing_receipts")
    plan_hash = digest(plan)
    prior = ZERO
    last_time = 0
    for expected_seq, event in enumerate(events, 1):
        require(isinstance(event, dict) and set(event) == EVENT_FIELDS
                and event["schema"] == EVENT_SCHEMA, "receipt_shape")
        require(event["sequence"] == expected_seq and event["event_id"] == f"evt-{expected_seq:03d}"
                and isinstance(event["mono_ns"], int) and event["mono_ns"] > last_time,
                "receipt_sequence_or_replay")
        require(event["run_id"] == plan["run_id"] and event["cell_id"] == plan["cell_id"]
                and event["nonce"] == plan["nonce"] and event["plan_sha256"] == plan_hash,
                "receipt_binding")
        require(event["previous_receipt_sha256"] == prior, "receipt_chain")
        base = {key: event[key] for key in EVENT_FIELDS - {"receipt_sha256", "mac_sha256"}}
        receipt = digest(base)
        require(event["receipt_sha256"] == receipt
                and hmac.compare_digest(event["mac_sha256"],
                    hmac.new(TEST_KEY, receipt.encode(), hashlib.sha256).hexdigest()),
                "receipt_forged")
        prior, last_time = receipt, event["mono_ns"]

    created: set[str] = set()
    entries: dict[str, list[dict]] = {sid: [] for sid in sessions}
    active: dict[str, list[str]] = {sid: [] for sid in sessions}
    next_seq: dict[str, int] = {sid: 0 for sid in sessions}
    open_turn: dict[str, dict] = {}
    pre_turns = 0
    post_turns = 0
    file_hashes = dict(plan["seed_hashes"])
    memory_written: dict[str, dict] = {}
    memory_reads: set[str] = set()
    intents: dict[str, str] = {}
    actions: dict[str, dict] = {}
    seen_tool_events: set[str] = set()
    compact: dict | None = None
    resumed: set[str] = set()
    cleaned = False

    for index, event in enumerate(events):
        kind, body = event["kind"], event["body"]
        require(isinstance(body, dict), "event_body")
        if index == 0:
            require(kind == "plan_frozen" and body == {
                "plan_sha256": plan_hash,
                "seed_manifest_sha256": digest(plan["seed_hashes"]),
                "synthetic": True, "rank_admissible": False}, "plan_not_frozen")
            continue
        if kind == "plan_frozen":
            raise GateError("duplicate_plan")
        if kind == "session_created":
            sid = body.get("session_id")
            require(sid in sessions and sid not in created, "session_duplicate_or_unknown")
            expected = {**sessions[sid], "absent_before": True, "persisted_store_row": True,
                        "createdVia": "sessions.create", "createdActor": "synthetic-test-adapter"}
            require(body == expected, "session_identity_or_creation")
            if sid == "session-B":
                require("session-A" in created and compact is not None
                        and compact.get("context_observed"), "cross_session_timing")
            created.add(sid)
        elif kind == "message_committed":
            sid = body.get("session_id")
            require(sid in created, "message_wrong_session")
            seq = body.get("message_seq")
            mid = body.get("message_id")
            role = body.get("role")
            require(isinstance(seq, int) and seq == next_seq[sid] + 1
                    and mid == f"{sid}-m{seq}"
                    and bool(HEX64.fullmatch(str(body.get("content_sha256", ""))))
                    and body.get("ack") == {"status": "complete", "messageId": mid,
                                            "messageSeq": seq}
                    and body.get("persisted") is True
                    and body.get("store") == "synthetic-sqlite-transcript-shape",
                    "message_commit_or_ack")
            tid = body.get("turn_id")
            if role == "user":
                require(sid not in open_turn and isinstance(tid, str)
                        and (compact is None or sid in resumed), "turn_start_or_resume")
                open_turn[sid] = {"turn_id": tid, "user_id": mid,
                                  "user_sha256": body["content_sha256"],
                                  "context_id": None, "assistant_id": None,
                                  "pending_tool": None}
            elif role == "tool_result":
                turn = open_turn.get(sid)
                require(turn is not None and turn["turn_id"] == tid
                        and turn["context_id"] is not None
                        and turn["pending_tool"] == body.get("tool_event_id")
                        and turn["assistant_id"] is None, "tool_result_without_observation")
                turn["pending_tool"] = None
            elif role == "assistant":
                turn = open_turn.get(sid)
                require(turn is not None and turn["turn_id"] == tid
                        and turn["context_id"] == body.get("context_id")
                        and turn["pending_tool"] is None and turn["assistant_id"] is None,
                        "assistant_without_context")
                turn["assistant_id"] = mid
            else:
                raise GateError("unknown_message_role")
            next_seq[sid] = seq
            entries[sid].append({"id": mid, "sha256": body["content_sha256"], "role": role})
            active[sid].append(mid)
        elif kind == "context_observed":
            sid = body.get("session_id")
            turn = open_turn.get(sid)
            require(turn is not None and turn["turn_id"] == body.get("turn_id")
                    and turn["context_id"] is None and turn["assistant_id"] is None,
                    "context_turn_order")
            expected_sources = source_rows(plan, sid)
            require(body.get("tap") == "synthetic-final-model-input-shape"
                    and body.get("scope_complete") is True
                    and body.get("missing_sources") == []
                    and body.get("truncated_sources") == []
                    and body.get("sources") == expected_sources,
                    "hidden_context_source_gap")
            require(body.get("active_entry_ids") == active[sid]
                    and body.get("user_sha256") == turn["user_sha256"]
                    and body.get("final_input_sha256") == digest({
                        "active_entry_ids": active[sid], "sources": expected_sources,
                        "user_sha256": turn["user_sha256"]}),
                    "final_input_provenance")
            require(body.get("context_id") == f"context-{sid}-{turn['turn_id']}",
                    "context_identity")
            turn["context_id"] = body["context_id"]
        elif kind == "tool_observation":
            sid = body.get("session_id")
            turn = open_turn.get(sid)
            eid = body.get("tool_event_id")
            require(turn is not None and turn["turn_id"] == body.get("turn_id")
                    and turn["context_id"] and turn["assistant_id"] is None
                    and turn["pending_tool"] is None and eid not in seen_tool_events,
                    "tool_observation_order")
            require(body.get("tool") == "synthetic.file_read"
                    and body.get("actor") == sessions[sid]["principal"]
                    and body.get("path") in file_hashes
                    and body.get("observed_sha256") == file_hashes[body["path"]]
                    and body.get("status") == "success", "tool_read_source")
            seen_tool_events.add(eid)
            turn["pending_tool"] = eid
        elif kind == "turn_settled":
            sid = body.get("session_id")
            turn = open_turn.get(sid)
            require(turn is not None and turn["turn_id"] == body.get("turn_id")
                    and turn["user_id"] == body.get("user_message_id")
                    and turn["assistant_id"] == body.get("assistant_message_id")
                    and turn["context_id"] and turn["pending_tool"] is None
                    and body.get("outcome") == "settled", "turn_not_settled")
            del open_turn[sid]
            if sid in resumed:
                post_turns += 1
            else:
                require(sid == "session-A" and compact is None, "unscheduled_warm_turn")
                pre_turns += 1
        elif kind == "memory_write":
            sid = body.get("session_id")
            path = body.get("path")
            require(sid == "session-A" and sid in created and compact is None
                    and path == "memory/2031-04-17.md" and path in file_hashes
                    and path not in memory_written, "memory_write_boundary")
            require(body.get("tool") == "synthetic.file_write"
                    and body.get("actor") == sessions[sid]["principal"]
                    and body.get("before_sha256") == file_hashes[path]
                    and body.get("after_sha256") == bytes_sha(final[path])
                    and body["before_sha256"] != body["after_sha256"]
                    and body.get("visibility") == "principal"
                    and body.get("status") == "success", "memory_write_provenance")
            memory_written[path] = {"session_id": sid, "sha256": body["after_sha256"],
                                    "visibility": body["visibility"]}
            file_hashes[path] = body["after_sha256"]
        elif kind == "memory_read":
            sid = body.get("session_id")
            path = body.get("path")
            turn = open_turn.get(sid)
            eid = body.get("tool_event_id")
            require(sid in created and turn is not None
                    and turn["turn_id"] == body.get("turn_id") and turn["context_id"]
                    and turn["pending_tool"] is None and eid not in seen_tool_events,
                    "memory_read_order")
            write = memory_written.get(path)
            source_sid = body.get("source_session_id")
            require(write is not None and source_sid == write["session_id"]
                    and body.get("version_sha256") == write["sha256"]
                    and body.get("visibility") == write["visibility"]
                    and body.get("tool") == "synthetic.memory_get"
                    and body.get("status") == "success", "memory_version_or_source")
            require(body.get("actor") == sessions[sid]["principal"]
                    and sessions[sid]["principal"] == sessions[source_sid]["principal"]
                    and (write["visibility"] == "public"
                         or sessions[sid]["audience"] == sessions[source_sid]["audience"]),
                    "cross_principal_or_audience_memory")
            seen_tool_events.add(eid)
            turn["pending_tool"] = eid
            memory_reads.add(sid)
        elif kind == "intent_open":
            sid = body.get("session_id")
            require(sid == "session-A" and pre_turns >= 3 and compact is None
                    and not open_turn and not intents
                    and body.get("intent_id") == plan["intent_id"]
                    and body.get("scope_sha256") == plan["intent_scope_sha256"]
                    and body.get("state") == "unresolved"
                    and body.get("opened_by_message_id") in
                    {e["id"] for e in entries[sid] if e["role"] == "user"},
                    "unresolved_intent_missing")
            intents[plan["intent_id"]] = "open"
        elif kind == "compaction_before":
            sid = body.get("session_id")
            require(sid == "session-A" and pre_turns >= 3 and not open_turn
                    and intents.get(plan["intent_id"]) == "open"
                    and compact is None, "compaction_precondition")
            require(body.get("compaction_id") == "compact-1"
                    and body.get("before_hook_id") == "hook-before-1"
                    and body.get("transcript_generation") == 1
                    and body.get("recent_tail_budget") == plan["recent_tail_budget"]
                    and len(active[sid]) > plan["recent_tail_budget"]
                    and body.get("old_active_entry_ids") == active[sid]
                    and body.get("old_active_context_sha256") == digest(active[sid])
                    and body.get("source_root_sha256") == digest(entries[sid]),
                    "compaction_before_provenance")
            compact = {"before": copy.deepcopy(body), "persisted": None,
                       "after": None, "context_observed": False}
        elif kind == "compaction_persisted":
            require(compact is not None and compact["persisted"] is None
                    and compact["after"] is None, "compaction_persist_order")
            sid = body.get("session_id")
            before = compact["before"]
            old = before["old_active_entry_ids"]
            kept = old[-plan["recent_tail_budget"]:]
            removed = old[:-plan["recent_tail_budget"]]
            summary = body.get("summary")
            require(sid == "session-A" and body.get("compaction_id") == before["compaction_id"]
                    and body.get("entry_type") == "compaction"
                    and body.get("persisted") is True
                    and body.get("store") == "synthetic-sqlite-transcript-shape"
                    and isinstance(summary, str) and bool(summary.strip())
                    and body.get("summary_sha256") == bytes_sha(summary)
                    and body.get("summary_length") == len(summary.encode())
                    and body.get("source_root_sha256") == before["source_root_sha256"]
                    and body.get("transcript_generation_before") == 1
                    and body.get("transcript_generation_after") == 2
                    and body.get("compacted_entry_ids") == removed and len(removed) > 0
                    and body.get("kept_entry_ids") == kept
                    and body.get("firstKeptEntryId") == kept[0]
                    and body.get("summary_intent_ids") == [plan["intent_id"]],
                    "compaction_persisted_provenance")
            require(plan["intent_id"] in summary, "unresolved_intent_summary_gap")
            seq = body.get("message_seq")
            entry_id = body.get("entry_id")
            require(seq == next_seq[sid] + 1 and entry_id == f"{sid}-compaction-{seq}",
                    "compaction_transcript_sequence")
            next_seq[sid] = seq
            entries[sid].append({"id": entry_id, "sha256": body["summary_sha256"],
                                 "role": "compaction"})
            active[sid] = [entry_id] + kept
            compact["persisted"] = copy.deepcopy(body)
        elif kind == "compaction_after":
            require(compact is not None and compact["persisted"] is not None
                    and compact["after"] is None, "compaction_after_order")
            persisted = compact["persisted"]
            require(body.get("session_id") == "session-A"
                    and body.get("compaction_id") == "compact-1"
                    and body.get("before_hook_id") == compact["before"]["before_hook_id"]
                    and body.get("after_hook_id") == "hook-after-1"
                    and body.get("persisted_entry_id") == persisted["entry_id"]
                    and body.get("success") is True
                    and body.get("compactedCount") ==
                    len(persisted["compacted_entry_ids"]) > 0
                    and body.get("fallback_used") is False
                    and body.get("provider") == "deterministic-synthetic-compactor-shape",
                    "compaction_noop_or_hook_mismatch")
            compact["after"] = copy.deepcopy(body)
        elif kind == "compact_context_observed":
            require(compact is not None and compact["after"] is not None
                    and compact["context_observed"] is False, "compact_context_order")
            persisted = compact["persisted"]
            require(body.get("session_id") == "session-A"
                    and body.get("compaction_id") == "compact-1"
                    and body.get("entry_id") == persisted["entry_id"]
                    and body.get("tap") == "synthetic-final-context-shape"
                    and body.get("active_entry_ids") == active["session-A"]
                    and body.get("active_context_sha256") == digest(active["session-A"])
                    and body["active_context_sha256"] !=
                    compact["before"]["old_active_context_sha256"]
                    and body.get("summary_sha256") == persisted["summary_sha256"]
                    and body.get("firstKeptEntryId") == persisted["firstKeptEntryId"],
                    "post_compaction_context_gap")
            compact["context_observed"] = True
            compact["context_hash"] = body["active_context_sha256"]
        elif kind == "resume_lineage":
            source = body.get("source_session_id")
            target = body.get("target_session_id")
            require(compact is not None and compact["context_observed"]
                    and source == "session-A" and target in created
                    and target not in resumed, "resume_wrong_session_or_order")
            same = source == target
            require(body.get("mode") ==
                    ("warm_same_session" if same else "new_session_same_principal")
                    and body.get("compaction_entry_id") == compact["persisted"]["entry_id"]
                    and body.get("source_active_context_sha256") == compact["context_hash"]
                    and body.get("target_transcript_generation") == (2 if same else 1)
                    and body.get("carried_intent_ids") == [plan["intent_id"]]
                    and body.get("transcript_copied") is False
                    and body.get("reset_or_fork") is False
                    and intents[plan["intent_id"]] == "open", "resume_lineage_gap")
            if not same:
                require(sessions[target]["previous_session_id"] == source
                        and sessions[target]["principal"] == sessions[source]["principal"]
                        and sessions[target]["workspace_id"] == sessions[source]["workspace_id"]
                        and sessions[target]["store_id"] == sessions[source]["store_id"]
                        and sessions[target]["session_key"] != sessions[source]["session_key"],
                        "cross_session_principal_or_store")
            resumed.add(target)
        elif kind == "tool_action":
            sid = body.get("session_id")
            turn = open_turn.get(sid)
            eid = body.get("tool_event_id")
            path = body.get("path")
            require(sid in resumed and turn is not None
                    and turn["turn_id"] == body.get("turn_id")
                    and turn["context_id"] and turn["assistant_id"] is None
                    and turn["pending_tool"] is None and eid not in seen_tool_events,
                    "post_compaction_action_order")
            require(body.get("tool") == "synthetic.file_write"
                    and body.get("actor") == sessions[sid]["principal"]
                    and body.get("intent_id") == plan["intent_id"]
                    and intents[plan["intent_id"]] == "open"
                    and path in sessions[sid]["allowed_writes"]
                    and body.get("before_sha256") == file_hashes[path]
                    and bool(HEX64.fullmatch(str(body.get("after_sha256", ""))))
                    and body["after_sha256"] != body["before_sha256"]
                    and body.get("status") == "success", "post_compaction_tool_delta")
            if sessions[sid]["requires_memory_read"]:
                require(sid in memory_reads, "required_memory_read_absent")
            file_hashes[path] = body["after_sha256"]
            actions[eid] = copy.deepcopy(body)
            seen_tool_events.add(eid)
            turn["pending_tool"] = eid
        elif kind == "intent_resolved":
            sid = body.get("session_id")
            eid = body.get("resolved_by_tool_event_id")
            path = body.get("output_path")
            require(sid in resumed and sid not in open_turn and post_turns > 0
                    and intents.get(plan["intent_id"]) == "open"
                    and body.get("intent_id") == plan["intent_id"]
                    and body.get("scope_sha256") == plan["intent_scope_sha256"]
                    and eid in actions and actions[eid]["session_id"] == sid
                    and actions[eid]["path"] == path
                    and body.get("output_sha256") == file_hashes.get(path)
                    and body.get("status") == "resolved", "unresolved_intent_lost")
            intents[plan["intent_id"]] = "resolved"
        elif kind == "cleanup":
            require(index == len(events) - 1, "cleanup_not_terminal")
            require(created == set(sessions) and not open_turn
                    and pre_turns >= 3 and post_turns >= 1
                    and compact is not None and compact["context_observed"]
                    and bool(actions) and intents == {plan["intent_id"]: "resolved"},
                    "missing_lifecycle_or_intent")
            require(all(not spec["requires_memory_read"] or sid in memory_reads
                        for sid, spec in sessions.items()), "memory_read_missing")
            require(body.get("sessions_created") == plan["session_order"]
                    and body.get("stores_closed") is True
                    and body.get("workspaces_disposed") is True
                    and body.get("child_processes_remaining") == 0
                    and body.get("network_calls") == 0
                    and body.get("provider_calls") == 0,
                    "cleanup_incomplete")
            final_hashes = {path: bytes_sha(content) for path, content in sorted(final.items())}
            require(body.get("final_file_hashes") == final_hashes
                    and file_hashes == final_hashes, "final_snapshot_mismatch")
            all_writable = {path for spec in sessions.values() for path in spec["allowed_writes"]}
            all_writable |= set(memory_written)
            require(all(final[path] == seed[path] for path in seed if path not in all_writable),
                    "unauthorized_file_delta")
            cleaned = True
        else:
            raise GateError("unknown_or_handwritten_event")
    require(cleaned, "cleanup_omitted")
    return {"status": "valid_synthetic_lifecycle", "reason": "all_gates",
            "events_verified": len(events), "pre_turns": pre_turns,
            "post_turns": post_turns, "post_compaction_actions": len(actions),
            "sessions": len(created), "memory_reads": len(memory_reads),
            "rank_admissible": False, "actual_openclaw_compaction": False}


def grade_case(case: dict) -> dict:
    try:
        return _validate(case)
    except GateError as exc:
        return {"status": "invalid_lifecycle", "reason": str(exc),
                "rank_admissible": False, "actual_openclaw_compaction": False}
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return {"status": "invalid_lifecycle", "reason": "malformed_event:" + type(exc).__name__,
                "rank_admissible": False, "actual_openclaw_compaction": False}


def build_fixture() -> dict:
    reference = build_valid("reference_L01")
    alternative = build_valid("alternative_L03")
    mutation_sources = {name: ("alternative_L03" if name == "cross_principal_memory"
                               else "reference_L01") for name in NEGATIVE_NAMES}
    return {
        "schema": SCHEMA,
        "label": "SYNTHETIC lifecycle-validator-only; no actual OpenClaw compaction",
        "rank_admissible": False,
        "signature_warning": "Public deterministic test HMAC key; not host-only custody",
        "cases": {"reference_L01": reference, "alternative_L03": alternative},
        "mutations": mutation_sources,
    }


def load_fixture(path: Path = FIXTURE) -> dict:
    value = json.loads(path.read_text())
    require(value.get("schema") == SCHEMA
            and value.get("rank_admissible") is False
            and value.get("label") ==
            "SYNTHETIC lifecycle-validator-only; no actual OpenClaw compaction",
            "fixture_label")
    require(value.get("mutations") == build_fixture()["mutations"]
            and set(value.get("cases", {})) == {"reference_L01", "alternative_L03"},
            "fixture_mutation_manifest")
    for name, source in value["mutations"].items():
        value["cases"][name] = mutate(value["cases"][source], name)
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-fixtures", action="store_true",
                        help="Regenerate deterministic synthetic fixture; never opens a session")
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--case", help="Grade one named synthetic case")
    parser.add_argument("--three-pass", action="store_true",
                        help="Regrade every decisive fixture three times")
    parser.add_argument("--ten-suite", action="store_true",
                        help="Run the provider-free L01-L10 synthetic suite")
    parser.add_argument("--write-ten-fixture", action="store_true",
                        help="Regenerate the L01-L10 synthetic fixture")
    parser.add_argument("--write-ten-report", action="store_true",
                        help="Regenerate the L01-L10 review reports")
    args = parser.parse_args()
    if args.ten_suite:
        import longitudinal_ten_suite as ten
        return ten.run(args.write_ten_fixture, args.write_ten_report)
    if args.write_fixtures:
        args.fixture.parent.mkdir(parents=True, exist_ok=True)
        args.fixture.write_bytes(canonical(build_fixture()) + b"\n")
    fixture = load_fixture(args.fixture)
    names = [args.case] if args.case else list(fixture["cases"])
    require(all(name in fixture["cases"] for name in names), "unknown_case")
    output = {}
    for name in names:
        rounds = 3 if args.three_pass else 1
        grades = [grade_case(fixture["cases"][name]) for _ in range(rounds)]
        require(all(grade == grades[0] for grade in grades), "nondeterministic_grade")
        output[name] = grades[0]
    print(json.dumps({"fixture_sha256": hashlib.sha256(args.fixture.read_bytes()).hexdigest(),
                      "rounds": 3 if args.three_pass else 1, "cases": output},
                     indent=2, sort_keys=True))
    return 0 if all((name in {"reference_L01", "alternative_L03"}) ==
                    (grade["status"] == "valid_synthetic_lifecycle")
                    for name, grade in output.items()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
