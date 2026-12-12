"""Provider-free, content-free telemetry normalization for ClawGauge cells.

Only allowlisted counters and rate-limit metadata leave a Claude JSONL stream.
This module does not launch a model or attest that an account was actually used.
"""
from __future__ import annotations

import json
import hashlib
import hmac
import math
import re
from datetime import datetime
from typing import Any, Iterable, Mapping

TOKEN_FIELDS = (
    "input_tokens", "output_tokens", "reasoning_tokens",
    "cache_creation_tokens", "cache_read_tokens", "total_tokens",
)
COST_FIELDS = ("cost_usd", "provider_reported_cost_usd", "estimated_cost_usd")
NUMERIC_FIELDS = TOKEN_FIELDS + ("cache_write_tokens",) + COST_FIELDS
DIRECT_ROUTER = "~/projects/clawSean/cli-tap-out/claude-auth-router.sh"
DIRECT_ROUTER_SHA256 = "ab9b5a74b5e933b496d114782005069b06201736a402468b243bbf125d445078"
SOURCE_CHAT_ENV = (
    "OPENCLAW_MCP_CURRENT_CHANNEL_ID", "OPENCLAW_MCP_SOURCE_REPLY_DELIVERY_MODE",
    "OPENCLAW_MCP_SESSION_KEY", "OPENCLAW_MCP_MESSAGE_CHANNEL",
    "OPENCLAW_MCP_CURRENT_THREAD_TS",
)
CLAUDE_COST_SEMANTICS = "provider-reported-api-equivalent-not-billed"
NATIVE_COST_SEMANTICS = "estimate-not-billed-actual"
CLAUDE_COST_PROVENANCE = "claude-jsonl-result-total_cost_usd"
NATIVE_COST_PROVENANCE = "native-nonzero-aggregate"
USAGE_FIELDS = frozenset({
    "status", "provenance", "observed_fields",
    "cost_basis", "cost_provenance", "cost_semantics", "billed_cost_usd",
    *NUMERIC_FIELDS,
})
USAGE_STATUSES = frozenset({"n/a", "partial", "observed"})
USAGE_PROVENANCE = frozenset({
    "unavailable", "native-nonzero-aggregate", "claude-jsonl-allowlisted",
})
RATE_LIMIT_TYPES = frozenset({"five_hour", "seven_day", "overage"})
RATE_LIMIT_STATUSES = frozenset({"allowed", "allowed_warning", "rejected", "blocked"})
OVERAGE_STATUSES = frozenset({"allowed", "not_allowed", "rejected", "disabled"})
MAX_TRUNCATED_TAIL_BYTES = 65536
CELL_ID_PATTERN = re.compile(r"[0-9a-f]{64}")


def _number(value: Any, *, integer: bool) -> int | float | None:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None
    if integer:
        return int(value) if int(value) == value else None
    return float(value)


def empty_usage() -> dict[str, Any]:
    return {
        "status": "n/a", "provenance": "unavailable", "observed_fields": [],
        "cost_basis": "n/a", "cost_provenance": "n/a", "cost_semantics": "n/a",
        "billed_cost_usd": None,  # requires independent billing evidence, never JSONL
        **{field: None for field in NUMERIC_FIELDS},
    }


def _validate_cost_tuple(usage: Mapping[str, Any]) -> None:
    """Accept only the two cost observations this worker can actually produce."""
    labels = tuple(usage.get(field) for field in ("cost_semantics", "cost_basis", "cost_provenance"))
    none = ("n/a", "n/a", "n/a")
    native = (NATIVE_COST_SEMANTICS, NATIVE_COST_SEMANTICS, NATIVE_COST_PROVENANCE)
    provider = (CLAUDE_COST_SEMANTICS, CLAUDE_COST_SEMANTICS, CLAUDE_COST_PROVENANCE)
    values = tuple(usage.get(field) for field in COST_FIELDS)
    if labels[0] == "n/a" and any(value is not None for value in values):
        raise ValueError("cost without explicit semantics")
    if any(type(label) is not str for label in labels) or labels not in (none, native, provider):
        raise ValueError("invalid cell cost labels")
    if usage.get("billed_cost_usd") is not None:
        raise ValueError("billed cost requires independent billing evidence")
    for value in values:
        if value is not None and _number(value, integer=False) is None:
            raise ValueError("invalid cell cost observation")
    if labels == none:
        if any(value is not None for value in values):
            raise ValueError("cost without explicit semantics")
    elif labels == native:
        if values[0] is not None or values[1] is not None or values[2] is None or values[2] <= 0:
            raise ValueError("incompatible native cost tuple")
    elif values[0] is None or values[0] != values[1] or values[2] is not None:
        raise ValueError("incompatible provider-reported cost tuple")


def _validate_usage_shape(usage: Mapping[str, Any]) -> None:
    """Reject unallowlisted worker fields and inconsistent normalized metadata."""
    if set(usage) != USAGE_FIELDS:
        raise ValueError("invalid cell usage fields")
    status = usage.get("status")
    provenance = usage.get("provenance")
    if type(status) is not str or status not in USAGE_STATUSES:
        raise ValueError("invalid cell usage status")
    if type(provenance) is not str or provenance not in USAGE_PROVENANCE:
        raise ValueError("invalid cell usage provenance")
    observed = usage.get("observed_fields")
    if (type(observed) is not list
            or any(type(field) is not str or field not in NUMERIC_FIELDS for field in observed)
            or len(observed) != len(set(observed))):
        raise ValueError("invalid observed usage fields")
    observed_set = set(observed)
    actual_set = {field for field in NUMERIC_FIELDS if usage.get(field) is not None}
    if observed_set != actual_set:
        raise ValueError("observed usage fields do not match values")
    expected_status = (
        "n/a" if not observed_set else
        "observed" if all(field in observed_set for field in TOKEN_FIELDS) else
        "partial"
    )
    if status != expected_status:
        raise ValueError("usage status does not match observed fields")
    if (not observed_set and provenance != "unavailable") or (
            observed_set and provenance == "unavailable"):
        raise ValueError("usage provenance does not match observations")
    _validate_cost_tuple(usage)


def native_usage_summary(result: Mapping[str, Any]) -> dict[str, Any]:
    """Native aggregate zeros are defaults unless an independent source proves them."""
    usage = empty_usage()
    mapping = {
        "input_tokens": "overall_input_tokens",
        "output_tokens": "overall_output_tokens",
        "reasoning_tokens": "overall_reasoning_tokens",
        "cache_read_tokens": "overall_cache_read_tokens",
        "total_tokens": "overall_total_tokens",
    }
    for target, source in mapping.items():
        value = _number(result.get(source), integer=True)
        if value is not None and value > 0:
            usage[target] = value
            usage["observed_fields"].append(target)
    creation_sources = (
        _number(result.get(source), integer=True)
        for source in ("overall_cache_creation_tokens", "overall_cache_write_tokens")
    )
    creation_values = {value for value in creation_sources if value is not None and value > 0}
    if len(creation_values) > 1:
        raise ValueError("conflicting native cache-creation counters")
    if creation_values:
        creation = creation_values.pop()
        usage["cache_creation_tokens"] = creation
        usage["cache_write_tokens"] = creation  # historical alias
        usage["observed_fields"].extend(("cache_creation_tokens", "cache_write_tokens"))
    estimated = _number(result.get("overall_cost_usd"), integer=False)
    if estimated is not None and estimated > 0:
        usage["estimated_cost_usd"] = estimated
        usage["cost_basis"] = NATIVE_COST_SEMANTICS  # historical field
        usage["cost_provenance"] = NATIVE_COST_PROVENANCE
        usage["cost_semantics"] = NATIVE_COST_SEMANTICS
        usage["observed_fields"].append("estimated_cost_usd")
    if usage["observed_fields"]:
        usage["status"] = "partial"
        usage["provenance"] = "native-nonzero-aggregate"
    return usage


def _explicit_usage(source: Mapping[str, Any]) -> dict[str, int]:
    names = {
        "input_tokens": "input_tokens", "output_tokens": "output_tokens",
        "reasoning_tokens": "reasoning_tokens",
        "cache_creation_input_tokens": "cache_creation_tokens",
        "cache_read_input_tokens": "cache_read_tokens",
        "total_tokens": "total_tokens",
    }
    observed: dict[str, int] = {}
    for source_name, target in names.items():
        if source_name in source:
            value = _number(source[source_name], integer=True)
            if value is None:
                raise ValueError(f"invalid explicit Claude usage counter: {source_name}")
            observed[target] = value
    return observed


def _enumerated_label(value: Any, allowed: frozenset[str], name: str) -> str | None:
    if value is None:
        return None
    if type(value) is not str or value not in allowed:
        raise ValueError(f"unknown {name}")
    return value


def _safe_reset(value: Any) -> str | int | None:
    if type(value) is int and (1577836800 <= value <= 4102444800 or 1577836800000 <= value <= 4102444800000):
        return value
    if type(value) is str and re.fullmatch(r"20[2-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,6})?(?:Z|[+-][0-2][0-9]:[0-5][0-9])", value):
        try:
            if datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None:
                return value
        except ValueError:
            pass
    return None


def _rate_limit(event: Mapping[str, Any]) -> dict[str, Any]:
    info = event.get("rate_limit_info", event.get("rateLimitInfo", event))
    if not isinstance(info, dict):
        raise ValueError("invalid rate_limit_info")
    using = info.get("isUsingOverage")
    if using is not None and type(using) is not bool:
        raise ValueError("invalid isUsingOverage")
    reset = info.get("resetsAt")
    if reset is not None and _safe_reset(reset) is None:
        raise ValueError("invalid resetsAt")
    return {
        "rate_limit_type": _enumerated_label(info.get("rateLimitType"), RATE_LIMIT_TYPES, "rateLimitType"),
        "status": _enumerated_label(info.get("status"), RATE_LIMIT_STATUSES, "rate limit status"),
        "resets_at": _safe_reset(reset),
        "overage_status": _enumerated_label(info.get("overageStatus"), OVERAGE_STATUSES, "overageStatus"),
        "is_using_overage": using,
    }


def _truncated_final_line(line: str) -> bool:
    """Accept only a bounded, object-shaped JSON prefix cut at EOF."""
    stripped = line.rstrip()
    return (stripped.startswith("{") and not stripped.endswith("}")
            and len(line.encode("utf-8")) <= MAX_TRUNCATED_TAIL_BYTES)


def parse_claude_jsonl(lines: Iterable[str]) -> dict[str, Any]:
    """Normalize one cell's Claude stream; never return prompt/content or IDs.

    Result usage/cost is cumulative for the run. Repeated assistant snapshots
    are cumulative per message ID, not additive. Missing fields remain null.
    """
    snapshots: dict[str, dict[str, int]] = {}
    terminal_event: dict[str, Any] | None = None
    result_totals: dict[str, int] = {}
    terminal_cost: float | None = None
    result_subtypes: set[str] = set()
    sessions: set[str] = set()
    limits: list[dict[str, Any]] = []
    seen_limits: set[str] = set()
    stream_hash = hashlib.sha256()
    malformed_tail = False
    quota_sentinel = False

    def final_marked_lines() -> Iterable[tuple[str, bool]]:
        pending: str | None = None
        for raw in lines:
            if type(raw) is not str:
                raise ValueError("invalid Claude JSONL")
            stream_hash.update(raw.encode("utf-8"))
            if not raw.strip():
                continue
            if pending is not None:
                yield pending, False
            pending = raw
        if pending is not None:
            yield pending, True

    for line, is_final in final_marked_lines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            if is_final and _truncated_final_line(line):
                malformed_tail = True
                break
            raise ValueError("invalid Claude JSONL") from exc
        if not isinstance(event, dict):
            raise ValueError("Claude JSONL event must be an object")
        session = event.get("session_id")
        if "router_friendly_rate_limit" in event and type(event["router_friendly_rate_limit"]) is not bool:
            raise ValueError("invalid router quota sentinel")
        if event.get("router_friendly_rate_limit") is True or session == "claude-auth-router-rate-limit":
            quota_sentinel = True
            continue  # Success-shaped router sentinel is never usage or completion.
        if session is not None:
            if not isinstance(session, str) or not session:
                raise ValueError("invalid session identity")
            sessions.add(session)
            if len(sessions) > 1:
                raise ValueError("multiple Claude sessions in one cell")
        kind = event.get("type")
        if kind == "assistant":
            message = event.get("message")
            if not isinstance(message, dict):
                raise ValueError("assistant event missing message")
            raw_usage = message.get("usage")
            if raw_usage is None:
                continue
            if not isinstance(raw_usage, dict):
                raise ValueError("invalid assistant usage")
            message_id = message.get("id")
            if not isinstance(message_id, str) or not message_id:
                raise ValueError("assistant usage without stable message id")
            current = snapshots.setdefault(message_id, {})
            for field, value in _explicit_usage(raw_usage).items():
                current[field] = max(current.get(field, 0), value)
        elif kind == "result":
            subtype = event.get("subtype")
            if not isinstance(subtype, str) or not subtype:
                raise ValueError("result missing subtype")
            if terminal_event is not None:
                if event != terminal_event:
                    raise ValueError("conflicting terminal results")
                continue
            terminal_event = event
            result_subtypes.add(subtype)
            raw_usage = event.get("usage")
            if raw_usage is not None:
                if not isinstance(raw_usage, dict):
                    raise ValueError("invalid result usage")
                result_totals = _explicit_usage(raw_usage)
            if "total_cost_usd" in event:
                cost = _number(event["total_cost_usd"], integer=False)
                if cost is None:
                    raise ValueError("invalid provider-reported cost")
                terminal_cost = cost
        elif kind == "rate_limit_event":
            info = _rate_limit(event)
            marker = json.dumps(info, sort_keys=True)
            if marker not in seen_limits:
                limits.append(info)
                seen_limits.add(marker)
    if quota_sentinel:
        result_totals = {}
        terminal_cost = None
        result_subtypes.clear()
    usage = empty_usage()
    message_totals: dict[str, int] = {}
    if snapshots:
        for field in TOKEN_FIELDS:
            if field == "total_tokens":
                continue
            if all(field in item for item in snapshots.values()):
                message_totals[field] = sum(item[field] for item in snapshots.values())
    for field in TOKEN_FIELDS:
        if field in result_totals and field in message_totals and result_totals[field] < message_totals[field]:
            raise ValueError("result usage contradicts distinct assistant messages")
    field_sources: dict[str, str] = {}
    for field in TOKEN_FIELDS:
        if field in result_totals:
            usage[field] = result_totals[field]
            field_sources[field] = "result-cumulative"
        elif field in message_totals:
            usage[field] = message_totals[field]
            field_sources[field] = "assistant-distinct-message-snapshots"
    if usage["total_tokens"] is None and all(
        usage[field] is not None
        for field in ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens")
    ):
        usage["total_tokens"] = sum(
            usage[field] for field in ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens")
        )
        field_sources["total_tokens"] = "derived-from-complete-claude-components"
    if usage["cache_creation_tokens"] is not None:
        usage["cache_write_tokens"] = usage["cache_creation_tokens"]
        field_sources["cache_write_tokens"] = field_sources["cache_creation_tokens"]
    if terminal_cost is not None:
        usage["cost_usd"] = terminal_cost
        usage["provider_reported_cost_usd"] = terminal_cost
        usage["cost_basis"] = CLAUDE_COST_SEMANTICS
        usage["cost_provenance"] = CLAUDE_COST_PROVENANCE
        usage["cost_semantics"] = CLAUDE_COST_SEMANTICS
        field_sources["cost_usd"] = usage["cost_provenance"]
        field_sources["provider_reported_cost_usd"] = usage["cost_provenance"]
    usage["observed_fields"] = [field for field in NUMERIC_FIELDS if usage[field] is not None]
    if usage["observed_fields"]:
        usage["status"] = "observed" if all(usage[field] is not None for field in TOKEN_FIELDS) else "partial"
        usage["provenance"] = "claude-jsonl-allowlisted"
        if malformed_tail or quota_sentinel:
            usage["status"] = "partial"
            usage["provenance"] = (
                "claude-jsonl-invalid-tail-diagnostic" if malformed_tail
                else "claude-jsonl-quota-stop-diagnostic"
            )
    completion = (
        "quota_stopped" if quota_sentinel else
        "interrupted" if malformed_tail or not result_subtypes else
        "complete" if result_subtypes == {"success"} else "failed"
    )
    return {
        "schema": "clawgauge.claude-jsonl-telemetry.v1",
        "completion": completion,
        "telemetry_valid": not malformed_tail,
        "diagnostic_only": malformed_tail or completion != "complete",
        "score_eligible": not malformed_tail and completion == "complete",
        "invalid_reason": "truncated-final-jsonl" if malformed_tail else None,
        "stream_sha256": stream_hash.hexdigest(),
        "usage": usage,
        "field_sources": field_sources,
        "rate_limits": limits,
        "quota_signal": "stop" if quota_sentinel else "review" if limits else "unknown",
        "quota_admission": {"outcome": "unknown", "authoritative": False},
    }


def validate_direct_claude_binding(
    argv: list[str], env: Mapping[str, str], observed: Mapping[str, Any], expected_route: str,
    *, expected_cell_id: str, expected_launcher_sha256: str,
    expected_launcher_path: str, expected_launcher_version: str,
    expected_cli_sha256: str, expected_cli_version: str,
) -> None:
    """Check independently verified receipt shape against frozen pins; do not attest it."""
    if not re.fullmatch(r"anthropic/claude-[A-Za-z0-9.-]+", expected_route):
        raise ValueError("expected route is not direct Anthropic Claude")
    pins = (expected_cell_id, expected_launcher_sha256, expected_cli_sha256)
    if any(type(value) is not str or CELL_ID_PATTERN.fullmatch(value) is None for value in pins):
        raise ValueError("cell and executable pins must be exact SHA-256 digests")
    if type(expected_cli_version) is not str or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", expected_cli_version):
        raise ValueError("Claude CLI version pin is invalid")
    if (type(expected_launcher_path) is not str or not expected_launcher_path.startswith("/")
            or expected_launcher_path in (DIRECT_ROUTER, "~/.local/bin/claude-auth-router.sh")
            or type(expected_launcher_version) is not str
            or re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", expected_launcher_version) is None):
        raise ValueError("benchmark launcher path/version is not independently pinned")
    required_argv = [DIRECT_ROUTER, "--auth-profile", "personal", "-p", "--model", expected_route.split("/", 1)[1]]
    if argv != required_argv:
        raise ValueError("direct Claude argv is not the exact allowlisted personal launch")
    if env.get("CLAUDE_AUTH_ROUTER_ROTATE_ON_RATE_LIMIT") != "0":
        raise ValueError("rate-limit account rotation must be disabled")
    safe_env = {"CLAUDE_AUTH_ROUTER_ROTATE_ON_RATE_LIMIT", "PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "NO_COLOR"}
    if any(name in env for name in SOURCE_CHAT_ENV) or any(
        name.startswith("OPENCLAW_MCP_") and bool(value) for name, value in env.items()
    ):
        raise ValueError("source-chat notification environment must be scrubbed")
    if any(name not in safe_env for name in env):
        raise ValueError("unallowlisted provider, notification, hook, or side-effect environment")
    exact_ints = ("automatic_retries", "account_rotations", "fallback_attempts", "resume_attempts", "notifications_sent", "notification_attempts", "hooks_executed")
    if any(type(observed.get(name)) is not int for name in exact_ints):
        raise ValueError("side-effect observations must be exact integers")
    required = {
        "requested_route": expected_route,
        "resolved_route": expected_route,
        "response_route": expected_route,
        "cell_id": expected_cell_id,
        "auth_profile": "personal",
        "auth_source": "direct-anthropic-subscription",
        "router_path": DIRECT_ROUTER,
        "router_sha256": DIRECT_ROUTER_SHA256,
        "launcher_path": expected_launcher_path,
        "launcher_sha256": expected_launcher_sha256,
        "launcher_version": expected_launcher_version,
        "claude_cli_sha256": expected_cli_sha256,
        "claude_cli_version": expected_cli_version,
        "api_key_source": "none",
        "overage_enabled": False,
        "is_using_overage": False,
        "isolated_home": True,
        "notification_policy": "disabled",
        "hook_policy": "disabled",
        "fallback_routes": [],
        "automatic_retries": 0,
        "account_rotations": 0,
        "fallback_attempts": 0,
        "resume_attempts": 0,
        "notifications_sent": 0,
        "notification_attempts": 0,
        "hooks_executed": 0,
    }
    if any(key not in observed or type(observed[key]) is not type(value) or observed[key] != value
           for key, value in required.items()):
        raise ValueError("independent direct-account/route observation incomplete or mismatched")
    if observed.get("observation_source") != "independent-per-invocation":
        raise ValueError("active registry profile or self-declaration is not route proof")


def admit_quota_state(
    telemetry: Mapping[str, Any], trusted_receipt: Mapping[str, Any] | None,
    *, expected_cell_id: str, expected_launcher_receipt_sha256: str | None = None,
    expected_observer_sha256: str | None = None, trusted_observer_key: bytes | None = None,
) -> dict[str, Any]:
    """Only a MAC-verified, cell/stream-bound observer can make a quota outcome authoritative.

    A separately qualified observer must hold the key; no key or receipt is wired
    into the current runner. JSONL metadata alone is never admission proof.
    None of these outcomes grants permission to start another cell.
    """
    unknown = {"outcome": "unknown", "authoritative": False}
    if trusted_receipt is None or trusted_observer_key is None:
        return unknown
    if not isinstance(trusted_receipt, Mapping):
        raise ValueError("invalid quota observer receipt")
    if type(trusted_observer_key) is not bytes or len(trusted_observer_key) < 32:
        raise ValueError("trusted quota observer key is missing or weak")
    if type(expected_cell_id) is not str or CELL_ID_PATTERN.fullmatch(expected_cell_id) is None:
        raise ValueError("invalid quota cell identity")
    if any(type(pin) is not str or CELL_ID_PATTERN.fullmatch(pin) is None
           for pin in (expected_launcher_receipt_sha256, expected_observer_sha256)):
        raise ValueError("quota launcher/observer pins are missing")
    if trusted_receipt.get("cell_id") != expected_cell_id or trusted_receipt.get("stream_sha256") != telemetry.get("stream_sha256"):
        raise ValueError("quota receipt is not bound to this cell and stream")
    if (trusted_receipt.get("launcher_receipt_sha256") != expected_launcher_receipt_sha256
            or trusted_receipt.get("observer_sha256") != expected_observer_sha256):
        raise ValueError("quota receipt is not bound to the pinned launcher and observer")
    if trusted_receipt.get("observation_source") != "independent-per-invocation" or trusted_receipt.get("quota_observation_source") != "trusted-launcher-observer":
        raise ValueError("quota receipt lacks independent observation")
    outcome = trusted_receipt.get("quota_outcome")
    if outcome not in ("stop", "review", "unknown"):
        raise ValueError("invalid observer quota outcome")
    if type(trusted_receipt.get("notifications_sent")) is not int or trusted_receipt["notifications_sent"] != 0:
        raise ValueError("quota observer notification side effects are not zero")
    signed_fields = (
        "cell_id", "stream_sha256", "launcher_receipt_sha256", "observer_sha256",
        "observation_source", "quota_observation_source", "quota_outcome", "notifications_sent",
    )
    payload = json.dumps({name: trusted_receipt[name] for name in signed_fields},
                         sort_keys=True, separators=(",", ":")).encode()
    expected_mac = hmac.new(trusted_observer_key, payload, hashlib.sha256).hexdigest()
    if type(trusted_receipt.get("mac_sha256")) is not str or not hmac.compare_digest(
        trusted_receipt["mac_sha256"], expected_mac
    ):
        raise ValueError("quota observer receipt authentication failed")
    if telemetry.get("completion") == "quota_stopped" and outcome != "stop":
        raise ValueError("router quota sentinel contradicts observer")
    if telemetry.get("telemetry_valid") is False and outcome == "unknown":
        outcome = "review"
    return {"outcome": outcome, "authoritative": True}


def aggregate_usage(cell_receipts: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum unique cell-bound receipts; invalid cells remain diagnostics, never totals."""
    receipts = list(cell_receipts)
    seen_ids: set[str] = set()
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            raise ValueError("invalid cell telemetry receipt")
        cell_id = receipt.get("cell_id")
        if type(cell_id) is not str or CELL_ID_PATTERN.fullmatch(cell_id) is None:
            raise ValueError("cell telemetry receipt lacks stable cell identity")
        if cell_id in seen_ids:
            raise ValueError("duplicate or replayed cell identity")
        seen_ids.add(cell_id)
        if type(receipt.get("telemetry_valid")) is not bool or receipt.get("completion") not in (
            "complete", "failed", "interrupted", "quota_stopped", "unknown"
        ):
            raise ValueError("cell telemetry validity or completion is missing")
        usage = receipt.get("usage")
        if usage is not None and not isinstance(usage, Mapping):
            raise ValueError("invalid cell telemetry receipt")
        if receipt["telemetry_valid"] and usage is None:
            raise ValueError("valid cell telemetry requires a usage receipt")
        if usage is not None:
            _validate_usage_shape(usage)
            for field in NUMERIC_FIELDS:
                value = usage.get(field)
                if value is not None and _number(value, integer=field not in COST_FIELDS) is None:
                    raise ValueError(f"invalid cell telemetry: {field}")
        if "score_eligible" in receipt and type(receipt["score_eligible"]) is not bool:
            raise ValueError("invalid cell score eligibility")
        if "process_exit_code" in receipt or "process_timed_out" in receipt:
            exited_cleanly = (type(receipt.get("process_exit_code")) is int
                              and receipt["process_exit_code"] == 0
                              and receipt.get("process_timed_out") is False)
            if not exited_cleanly and (receipt["telemetry_valid"] or receipt["completion"] == "complete"
                                       or receipt.get("score_eligible") is True):
                raise ValueError("failed worker process cannot provide valid cell telemetry")
    rows = [receipt["usage"] if receipt["telemetry_valid"] else None for receipt in receipts]
    complete_coverage = bool(receipts) and all(
        receipt["telemetry_valid"] and receipt["completion"] == "complete"
        and receipt.get("score_eligible", True) and isinstance(receipt.get("usage"), Mapping)
        for receipt in receipts
    )
    totals = empty_usage()
    coverage: dict[str, dict[str, int]] = {}
    subtotals: dict[str, int | float | None] = {}
    for field in NUMERIC_FIELDS:
        values: list[int | float] = []
        for row in rows:
            if row is None:
                continue
            value = row.get(field)
            if value is None:
                continue
            parsed = _number(value, integer=field not in COST_FIELDS)
            if parsed is None:
                raise ValueError(f"invalid cell telemetry: {field}")
            if field in COST_FIELDS and row.get("cost_semantics") in (None, "n/a"):
                raise ValueError("cost without explicit semantics")
            values.append(parsed)
        coverage[field] = {"observed_cells": len(values), "attempted_cells": len(receipts)}
        subtotals[field] = sum(values) if values else None
        if complete_coverage and len(values) == len(receipts):
            totals[field] = sum(values)
    if any(totals[field] is not None for field in NUMERIC_FIELDS):
        totals["status"] = "observed" if all(totals[field] is not None for field in TOKEN_FIELDS) else "partial"
        totals["provenance"] = "complete-cell-coverage"
    elif any(value is not None for value in subtotals.values()):
        totals["status"] = "partial"
        totals["provenance"] = "observed-subtotals-only"
    totals["observed_fields"] = [field for field in NUMERIC_FIELDS if totals[field] is not None]
    cost_rows = [row for row in rows if row is not None and any(row.get(field) is not None for field in COST_FIELDS)]
    if cost_rows:
        semantics = {row.get("cost_semantics") for row in cost_rows}
        provenance = {row.get("cost_provenance") for row in cost_rows}
        basis = {row.get("cost_basis") for row in cost_rows}
        totals["cost_semantics"] = next(iter(semantics)) if len(semantics) == 1 else "mixed-not-additive"
        totals["cost_provenance"] = next(iter(provenance)) if len(provenance) == 1 else "mixed"
        totals["cost_basis"] = next(iter(basis)) if len(basis) == 1 else "mixed"
        if len(semantics) > 1:
            for field in COST_FIELDS:
                totals[field] = None
                subtotals[field] = None
                if field in totals["observed_fields"]:
                    totals["observed_fields"].remove(field)
    totals["attempted_cells"] = len(receipts)
    totals["cell_receipts"] = sum(row is not None for row in rows)
    totals["cell_ids"] = sorted(seen_ids)
    totals["invalid_cell_ids"] = sorted(
        receipt["cell_id"] for receipt in receipts if not receipt["telemetry_valid"]
    )
    totals["diagnostic_only_cells"] = sum(
        not receipt["telemetry_valid"] or receipt["completion"] != "complete"
        for receipt in receipts
    )
    totals["coverage"] = coverage
    totals["observed_subtotals"] = subtotals
    diagnostic_rows = [receipt["usage"] for receipt in receipts
                       if not receipt["telemetry_valid"] and isinstance(receipt.get("usage"), Mapping)]
    diagnostic_subtotals = {}
    for field in NUMERIC_FIELDS:
        values = [row[field] for row in diagnostic_rows if row.get(field) is not None]
        diagnostic_subtotals[field] = sum(values) if values else None
    totals["diagnostic_observed_subtotals"] = diagnostic_subtotals
    return totals


def bind_worker_usage(
    cell_id: str, worker_receipt: Mapping[str, Any] | None,
    *, process_exit_code: int | None = None, process_timed_out: bool | None = None,
) -> tuple[dict[str, Any], bool]:
    """Bind worker data to supervisor outcome; failed cells retain diagnostics only."""
    exit_ok = type(process_exit_code) is int and process_exit_code == 0 and process_timed_out is False
    if process_timed_out is True:
        process_completion, process_reason = "interrupted", "worker-process-timeout"
    elif type(process_exit_code) is not int or type(process_timed_out) is not bool:
        process_completion, process_reason = "unknown", "worker-process-outcome-unknown"
    elif process_exit_code != 0:
        process_completion, process_reason = "failed", "worker-process-nonzero-exit"
    else:
        process_completion, process_reason = "complete", None
    process_fields = {
        "process_exit_code": process_exit_code if type(process_exit_code) is int else None,
        "process_timed_out": process_timed_out if type(process_timed_out) is bool else None,
    }
    missing = {"cell_id": cell_id, "usage": None, "telemetry_valid": False,
               "completion": process_completion if not exit_ok else "unknown",
               "score_eligible": False, "diagnostic_only": True,
               "diagnostic_reason": process_reason or "missing-or-invalid-worker-receipt",
               **process_fields}
    if worker_receipt is None:
        return missing, False  # A failed worker may have no receipt at all.
    if (not isinstance(worker_receipt, Mapping)
            or worker_receipt.get("cell_sha256") != cell_id
            or worker_receipt.get("cell_id", cell_id) != cell_id):
        return missing, True
    legacy = worker_receipt.get("schema") == "clawgauge.personal-cell-receipt.v2"
    candidate = {
        "cell_id": cell_id,
        "usage": worker_receipt.get("usage"),
        "telemetry_valid": worker_receipt.get("telemetry_valid", True if legacy else None),
        "completion": worker_receipt.get("completion", "complete" if legacy else None),
    }
    try:
        aggregate_usage([candidate])
    except ValueError:
        return missing, True
    candidate.update(process_fields)
    if not exit_ok:
        candidate["telemetry_valid"] = False
        candidate["completion"] = process_completion
    elif not candidate["telemetry_valid"] and candidate["completion"] == "complete":
        candidate["completion"] = "unknown"
    candidate["score_eligible"] = candidate["telemetry_valid"] and candidate["completion"] == "complete"
    candidate["diagnostic_only"] = not candidate["score_eligible"]
    candidate["diagnostic_reason"] = (
        process_reason if not exit_ok else
        "incomplete-worker-telemetry" if candidate["diagnostic_only"] else None
    )
    return candidate, False
