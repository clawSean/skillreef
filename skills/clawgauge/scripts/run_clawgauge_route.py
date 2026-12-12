#!/usr/bin/env python3
"""Run one ClawGauge turn through an explicit, fail-closed model runtime."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


AGENT_ID = "clawgauge"
SESSION_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]+$")


class RouteError(RuntimeError):
    """Raised when the requested route cannot be proven exactly."""


def run(command: list[str], *, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def parse_json_output(result: subprocess.CompletedProcess[str], label: str) -> dict[str, Any]:
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RouteError(f"{label} failed: {detail}")
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RouteError(f"{label} did not return JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise RouteError(f"{label} returned a non-object JSON value")
    return value


def normalize_session_key(raw: str) -> tuple[str, str]:
    value = raw.strip()
    if not value or not SESSION_KEY_PATTERN.fullmatch(value):
        raise RouteError("session key contains unsupported characters")
    prefix = f"agent:{AGENT_ID}:"
    if value.startswith(prefix):
        bare = value[len(prefix) :]
        if not bare:
            raise RouteError("session key must include a name after the agent prefix")
        return value, bare
    if value.startswith("agent:"):
        raise RouteError(f"session key must belong to agent {AGENT_ID}")
    return f"{prefix}{value}", value


def parse_model_ref(raw: str) -> tuple[str, str]:
    value = raw.strip()
    if "/" not in value:
        raise RouteError("model must be a canonical provider/model reference")
    provider, model = value.split("/", 1)
    if not provider or not model:
        raise RouteError("model must be a canonical provider/model reference")
    return provider, model


def pin_route(*, session_key: str, model_ref: str, runtime: str, timeout: int) -> dict[str, Any]:
    params = json.dumps(
        {
            "key": session_key,
            "model": model_ref,
            "agentRuntime": runtime,
        },
        separators=(",", ":"),
    )
    result = run(
        [
            "openclaw",
            "gateway",
            "call",
            "sessions.patch",
            "--params",
            params,
            "--timeout",
            str(timeout * 1000),
            "--json",
        ],
        timeout=timeout + 10,
    )
    response = parse_json_output(result, "route pin")
    resolved = response.get("resolved")
    if not response.get("ok") or not isinstance(resolved, dict):
        raise RouteError(f"route pin was not accepted: {json.dumps(response, sort_keys=True)}")
    provider, model = parse_model_ref(model_ref)
    selected_runtime = resolved.get("agentRuntime")
    runtime_id = selected_runtime.get("id") if isinstance(selected_runtime, dict) else None
    if (
        resolved.get("modelProvider") != provider
        or resolved.get("model") != model
        or runtime_id != runtime
    ):
        raise RouteError(
            "route pin resolved differently than requested: "
            f"{json.dumps(resolved, sort_keys=True)}"
        )
    return response


def run_agent(
    *,
    bare_session_key: str,
    message: str,
    thinking: str,
    timeout: int,
) -> dict[str, Any]:
    result = run(
        [
            "openclaw",
            "agent",
            "--agent",
            AGENT_ID,
            "--session-key",
            bare_session_key,
            "--thinking",
            thinking,
            "--timeout",
            str(timeout),
            "--json",
            "--message",
            message,
        ],
        timeout=timeout + 60,
    )
    return parse_json_output(result, "ClawGauge turn")


def prove_route(envelope: dict[str, Any], *, model_ref: str, runtime: str) -> None:
    provider, model = parse_model_ref(model_ref)
    if envelope.get("status") != "ok":
        raise RouteError(f"ClawGauge turn did not complete: {envelope.get('status')!r}")
    try:
        meta = envelope["result"]["meta"]
        agent_meta = meta["agentMeta"]
        terminal = agent_meta["terminalReceipt"]
        trace = meta["executionTrace"]
        prompt_report = meta["systemPromptReport"]
    except (KeyError, TypeError) as exc:
        raise RouteError(f"ClawGauge receipt is incomplete: missing {exc}") from exc

    requested = terminal.get("requested", {})
    effective = terminal.get("effective", {})
    exact = (
        requested.get("provider") == provider
        and requested.get("model") == model
        and effective.get("provider") == provider
        and effective.get("model") == model
        and effective.get("responseModel") == model
        and trace.get("fallbackUsed") is False
        and agent_meta.get("agentHarnessId") == runtime
        and prompt_report.get("sandbox", {}).get("sandboxed") is True
    )
    if not exact:
        proof = {
            "requested": requested,
            "effective": effective,
            "fallbackUsed": trace.get("fallbackUsed"),
            "agentHarnessId": agent_meta.get("agentHarnessId"),
            "sandbox": prompt_report.get("sandbox"),
        }
        raise RouteError(f"exact ClawGauge route proof failed: {json.dumps(proof, sort_keys=True)}")


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Atomically pin a ClawGauge session to an exact model/runtime, run one "
            "turn, and fail unless the terminal receipt proves that route with no fallback."
        )
    )
    parser.add_argument("--session-key", required=True, help="fresh ClawGauge session key")
    parser.add_argument("--model", required=True, help="canonical provider/model reference")
    parser.add_argument("--runtime", required=True, help="exact agent runtime, e.g. openclaw")
    message_group = parser.add_mutually_exclusive_group(required=True)
    message_group.add_argument("--message", help="synthetic benchmark prompt")
    message_group.add_argument("--message-file", type=Path, help="UTF-8 prompt file")
    parser.add_argument("--thinking", default="medium")
    parser.add_argument("--timeout", type=int, default=480)
    parser.add_argument("--out", type=Path, help="write the native agent envelope here")
    parser.add_argument(
        "--route-receipt",
        type=Path,
        help="write the accepted sessions.patch response here",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        full_session_key, bare_session_key = normalize_session_key(args.session_key)
        if args.timeout < 1:
            raise RouteError("timeout must be positive")
        message = (
            args.message_file.read_text(encoding="utf-8")
            if args.message_file is not None
            else args.message
        )
        if not message or not message.strip():
            raise RouteError("message must not be empty")
        pin = pin_route(
            session_key=full_session_key,
            model_ref=args.model,
            runtime=args.runtime,
            timeout=min(args.timeout, 60),
        )
        if args.route_receipt is not None:
            write_json(args.route_receipt, pin)
        envelope = run_agent(
            bare_session_key=bare_session_key,
            message=message,
            thinking=args.thinking,
            timeout=args.timeout,
        )
        prove_route(envelope, model_ref=args.model, runtime=args.runtime)
        if args.out is not None:
            write_json(args.out, envelope)
        json.dump(envelope, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    except (OSError, subprocess.TimeoutExpired, RouteError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
