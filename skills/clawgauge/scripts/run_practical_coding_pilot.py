#!/usr/bin/env python3
"""Run a small, hard-capped, one-shot coding comparison.

This is deliberately narrower than ClawGauge's agentic/public-leaderboard lane:
it sends only frozen synthetic task files to exact direct-API model routes,
accepts a detached JSON file export, and grades that export in an external
process. Calls are serialized, never retried, and admitted against conservative
token, cost, and wall-time reservations before the first call and before every
subsequent call.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import signal
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_UP
from pathlib import Path
from typing import Any


SCHEMA = "clawgauge.practical-coding-pilot.v1"
RESULT_SCHEMA = "clawgauge.practical-coding-result.v1"
SAFE_ROUTE_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
SAFE_ENV = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
ALLOWED_LIVE_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "xai": "https://api.x.ai/v1",
}


class PilotError(RuntimeError):
    """Fail-closed practical-pilot error."""


class CallStateUnknown(PilotError):
    """A request may have spent budget but returned no trustworthy usage."""


@dataclass(frozen=True)
class PreparedTask:
    task: dict[str, Any]
    prompt: str
    prompt_sha256: str
    estimated_input_tokens: int
    input_upper_tokens: int
    case_root: Path
    grader_root: Path
    verifier: Path
    grader_timeout_seconds: int


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def strict_object(value: Any, required: set[str], optional: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PilotError(f"{label} must be an object")
    missing = required - set(value)
    unknown = set(value) - required - optional
    if missing:
        raise PilotError(f"{label} missing fields: {sorted(missing)}")
    if unknown:
        raise PilotError(f"{label} has unknown fields: {sorted(unknown)}")
    return value


def decimal_field(value: Any, label: str, *, positive: bool = False) -> Decimal:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise PilotError(f"{label} must be a decimal string or integer")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise PilotError(f"{label} is not a decimal") from exc
    if not parsed.is_finite() or parsed < 0 or (positive and parsed <= 0):
        raise PilotError(f"{label} must be {'positive' if positive else 'nonnegative'}")
    return parsed


def int_field(value: Any, label: str, *, minimum: int = 0, maximum: int | None = None) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise PilotError(f"{label} must be an integer >= {minimum}")
    if maximum is not None and value > maximum:
        raise PilotError(f"{label} must be <= {maximum}")
    return value


def safe_relative(value: str) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        return False
    path = Path(value)
    return not path.is_absolute() and all(part not in {"", ".", "..", ".git"} for part in path.parts)


def tree_inventory_hash(root: Path) -> str:
    if not root.is_dir() or root.is_symlink():
        raise PilotError(f"missing or linked grader root: {root}")
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise PilotError(f"grader contains symlink: {path}")
        if path.is_file():
            if path.stat().st_nlink != 1:
                raise PilotError(f"grader file has unexpected hardlinks: {path}")
            files[path.relative_to(root).as_posix()] = sha256_file(path)
        elif not path.is_dir():
            raise PilotError(f"grader contains nonregular asset: {path}")
    return sha256_bytes(json.dumps(sorted(files.items()), separators=(",", ":")).encode())


def load_manifest(path: Path, *, allow_loopback: bool = False) -> dict[str, Any]:
    data = strict_object(
        json.loads(path.read_text(encoding="utf-8")),
        {
            "schema", "campaign_id", "claim_boundary", "task_manifest", "source_root",
            "runtime_root", "python_executable", "tasks", "routes", "repetitions", "automatic_retries", "bounds",
        },
        set(),
        "manifest",
    )
    if data["schema"] != SCHEMA:
        raise PilotError(f"expected schema {SCHEMA}")
    if not SAFE_ROUTE_ID.fullmatch(str(data["campaign_id"])):
        raise PilotError("campaign_id is unsafe")
    if not isinstance(data["claim_boundary"], str) or not data["claim_boundary"].strip():
        raise PilotError("claim_boundary must be nonempty")
    if data["automatic_retries"] != 0:
        raise PilotError("automatic_retries must be exactly zero")
    data["repetitions"] = int_field(data["repetitions"], "repetitions", minimum=1, maximum=3)
    if not isinstance(data["tasks"], list) or not data["tasks"] or len(set(data["tasks"])) != len(data["tasks"]):
        raise PilotError("tasks must be a nonempty unique list")
    if not all(isinstance(item, str) and item.startswith("cd-") for item in data["tasks"]):
        raise PilotError("task ids must be Coding-Depth ids")

    routes = data["routes"]
    if not isinstance(routes, list) or len(routes) < 2 or len(routes) > 4:
        raise PilotError("routes must contain two to four exact routes")
    seen: set[str] = set()
    normalized_routes = []
    for index, raw in enumerate(routes):
        route = strict_object(
            raw,
            {
                "id", "provider", "base_url", "model", "api_key_env", "max_output_tokens",
                "input_usd_per_million", "cached_input_usd_per_million", "output_usd_per_million",
            },
            set(),
            f"routes[{index}]",
        )
        route_id = route["id"]
        if not isinstance(route_id, str) or not SAFE_ROUTE_ID.fullmatch(route_id) or route_id in seen:
            raise PilotError(f"invalid or duplicate route id: {route_id!r}")
        seen.add(route_id)
        provider = route["provider"]
        if provider == "anthropic" or "claude" in str(route["model"]).lower():
            raise PilotError("Claude routes are parked and forbidden in this pilot")
        base_url = str(route["base_url"]).rstrip("/")
        if allow_loopback and provider == "mock":
            parsed = urllib.parse.urlparse(base_url)
            if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
                raise PilotError("mock route must use explicit loopback HTTP")
        elif provider not in ALLOWED_LIVE_ENDPOINTS or base_url != ALLOWED_LIVE_ENDPOINTS[provider]:
            raise PilotError(f"unapproved direct endpoint for provider {provider!r}")
        if not isinstance(route["model"], str) or not route["model"] or "/" in route["model"]:
            raise PilotError("route model must be one exact provider model id")
        if not isinstance(route["api_key_env"], str) or not SAFE_ENV.fullmatch(route["api_key_env"]):
            raise PilotError("api_key_env is unsafe")
        normalized = dict(route)
        normalized["base_url"] = base_url
        normalized["max_output_tokens"] = int_field(
            route["max_output_tokens"], f"{route_id}.max_output_tokens", minimum=256, maximum=32768
        )
        for field in ("input_usd_per_million", "cached_input_usd_per_million", "output_usd_per_million"):
            normalized[field] = decimal_field(route[field], f"{route_id}.{field}")
        normalized_routes.append(normalized)
    data["routes"] = normalized_routes

    bounds = strict_object(
        data["bounds"],
        {
            "aggregate_token_cap", "aggregate_cost_usd_cap", "input_overhead_tokens",
            "max_prompt_bytes", "response_body_max_bytes", "preflight_timeout_seconds",
            "cell_timeout_seconds", "campaign_timeout_seconds", "grader_grace_seconds",
        },
        set(),
        "bounds",
    )
    bounds["aggregate_token_cap"] = int_field(
        bounds["aggregate_token_cap"], "aggregate_token_cap", minimum=1, maximum=1_000_000
    )
    bounds["aggregate_cost_usd_cap"] = decimal_field(
        bounds["aggregate_cost_usd_cap"], "aggregate_cost_usd_cap", positive=True
    )
    bounds["input_overhead_tokens"] = int_field(
        bounds["input_overhead_tokens"], "input_overhead_tokens", minimum=0, maximum=10000
    )
    bounds["max_prompt_bytes"] = int_field(bounds["max_prompt_bytes"], "max_prompt_bytes", minimum=1024)
    bounds["response_body_max_bytes"] = int_field(
        bounds["response_body_max_bytes"], "response_body_max_bytes", minimum=4096, maximum=8_000_000
    )
    bounds["preflight_timeout_seconds"] = int_field(
        bounds["preflight_timeout_seconds"], "preflight_timeout_seconds", minimum=1, maximum=60
    )
    bounds["cell_timeout_seconds"] = int_field(
        bounds["cell_timeout_seconds"], "cell_timeout_seconds", minimum=10, maximum=900
    )
    bounds["campaign_timeout_seconds"] = int_field(
        bounds["campaign_timeout_seconds"], "campaign_timeout_seconds", minimum=60, maximum=7200
    )
    bounds["grader_grace_seconds"] = int_field(
        bounds["grader_grace_seconds"], "grader_grace_seconds", minimum=1, maximum=60
    )
    data["bounds"] = bounds
    return data


def validate_controller_runtime(manifest: dict[str, Any], project_root: Path) -> None:
    expected = resolve_manifest_path(project_root, manifest["python_executable"], "python_executable")
    observed = Path(sys.executable).resolve()
    if not expected.is_file() or observed != expected:
        raise PilotError(f"runner must use the pinned Python interpreter: {expected}")
    if sys.version_info < (3, 13):
        raise PilotError("runner requires Python 3.13 or newer for calibrated grading")


def resolve_manifest_path(project_root: Path, value: str, label: str) -> Path:
    if not isinstance(value, str) or not value:
        raise PilotError(f"{label} must be a path string")
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = project_root / path
    return path.resolve()


def load_task_catalog(manifest: dict[str, Any], project_root: Path) -> tuple[Path, Path, dict[str, dict[str, Any]]]:
    task_path = resolve_manifest_path(project_root, manifest["task_manifest"], "task_manifest")
    runtime_root = resolve_manifest_path(project_root, manifest["runtime_root"], "runtime_root")
    source_root = resolve_manifest_path(project_root, manifest["source_root"], "source_root")
    data = json.loads(task_path.read_text(encoding="utf-8"))
    allowed_suites = {"coding-depth-v2", "coding-depth-practical-v1"}
    if data.get("schema") != "clawgauge.manifest.v2" or data.get("suite_id") not in allowed_suites:
        raise PilotError("task_manifest is not an allowlisted Coding-Depth catalog")
    catalog = {task.get("id"): task for task in data.get("tasks", []) if isinstance(task, dict)}
    if any(task_id not in catalog for task_id in manifest["tasks"]):
        raise PilotError("manifest references an unknown Coding-Depth task")
    return source_root, runtime_root, catalog


def estimate_tokens(value: bytes) -> int:
    """Return a display-only rough token estimate; admission uses byte upper bounds."""
    return max(1, (len(value) + 3) // 4)


def build_prompt(task: dict[str, Any], source_root: Path, input_overhead: int, max_prompt_bytes: int) -> tuple[str, int]:
    case_root = source_root / task["case_root"]
    if not case_root.is_dir() or case_root.is_symlink():
        raise PilotError(f"missing or linked source case: {task['id']}")
    source_hashes = task.get("source_case_hashes")
    files = task.get("case_files")
    if not isinstance(source_hashes, dict) or not isinstance(files, list) or set(files) != set(source_hashes):
        raise PilotError(f"invalid frozen source inventory: {task['id']}")
    rendered: list[str] = []
    for relative in files:
        if not safe_relative(relative):
            raise PilotError(f"unsafe source path: {relative}")
        path = case_root / relative
        if not path.is_file() or path.is_symlink() or sha256_file(path) != source_hashes[relative]:
            raise PilotError(f"source drift: {task['id']}:{relative}")
        text = path.read_text(encoding="utf-8")
        rendered.append(
            f"<file path={json.dumps(relative)} sha256={json.dumps(source_hashes[relative])}>\n"
            f"{text}\n</file>"
        )
    contract = task.get("candidate_output_contract")
    if not isinstance(contract, dict):
        raise PilotError(f"missing output contract: {task['id']}")
    prompt = (
        "Solve this synthetic coding repair without tools or network access. Return only one JSON object; "
        "do not use Markdown fences. The object must have exactly two keys: files and summary. files is an "
        "array of objects with exactly path and content; each item gives a changed relative path and its "
        "complete replacement UTF-8 contents. summary is a short string. "
        "Do not return unchanged files. Obey the candidate output contract exactly.\n\n"
        f"TASK ID: {task['id']}\n"
        f"TASK:\n{task.get('prompt', '')}\n\n"
        f"CANDIDATE OUTPUT CONTRACT:\n{json.dumps(contract, sort_keys=True)}\n\n"
        "PUBLIC SYNTHETIC FILES:\n" + "\n\n".join(rendered)
    )
    prompt_bytes = len(prompt.encode("utf-8"))
    if prompt_bytes > max_prompt_bytes:
        raise PilotError(f"prompt exceeds max_prompt_bytes: {task['id']}")
    # UTF-8 byte count is a conservative upper bound for these providers' text
    # tokenizers; the fixed overhead covers request framing and role metadata.
    return prompt, prompt_bytes + input_overhead


def prepare_tasks(
    manifest: dict[str, Any], project_root: Path
) -> tuple[list[PreparedTask], Path, Path]:
    source_root, runtime_root, catalog = load_task_catalog(manifest, project_root)
    prepared: list[PreparedTask] = []
    for task_id in manifest["tasks"]:
        task = catalog[task_id]
        if not all(isinstance(cap, str) for cap in task.get("required_capabilities", [])):
            raise PilotError(f"invalid capabilities: {task_id}")
        if any("typescript" in cap.lower() or "node" in cap.lower() for cap in task.get("required_capabilities", [])):
            raise PilotError(f"practical pilot is Python-only: {task_id}")
        prompt, input_upper = build_prompt(
            task,
            source_root,
            manifest["bounds"]["input_overhead_tokens"],
            manifest["bounds"]["max_prompt_bytes"],
        )
        grader_root = runtime_root / task["grader_root"]
        if tree_inventory_hash(grader_root) != task.get("grader_tree_sha256"):
            raise PilotError(f"grader tree drift: {task_id}")
        components = task.get("grade_components")
        if not isinstance(components, list) or len(components) != 1:
            raise PilotError(f"expected one external grader: {task_id}")
        component = components[0]
        if component.get("kind") != "python" or component.get("role") != "score":
            raise PilotError(f"unsupported grader kind: {task_id}")
        verifier = grader_root / component.get("path", "")
        if not verifier.is_file() or verifier.is_symlink():
            raise PilotError(f"missing verifier: {task_id}")
        prepared.append(
            PreparedTask(
                task=task,
                prompt=prompt,
                prompt_sha256=sha256_bytes(prompt.encode("utf-8")),
                estimated_input_tokens=estimate_tokens(prompt.encode("utf-8")),
                input_upper_tokens=input_upper,
                case_root=source_root / task["case_root"],
                grader_root=grader_root,
                verifier=verifier,
                grader_timeout_seconds=int_field(
                    component.get("timeout_seconds"), f"{task_id}.grader_timeout_seconds", minimum=1, maximum=300
                ),
            )
        )
    return prepared, source_root, runtime_root


def worst_case_cost(route: dict[str, Any], input_upper_tokens: int) -> Decimal:
    return (
        Decimal(input_upper_tokens) * route["input_usd_per_million"]
        + Decimal(route["max_output_tokens"]) * route["output_usd_per_million"]
    ) / Decimal(1_000_000)


def build_plan(manifest: dict[str, Any], tasks: list[PreparedTask]) -> dict[str, Any]:
    cells = []
    sequence = 0
    token_reserve = 0
    cost_reserve = Decimal(0)
    time_reserve = 0
    for repetition in range(1, manifest["repetitions"] + 1):
        for task in tasks:
            for route in manifest["routes"]:
                sequence += 1
                tokens = task.input_upper_tokens + route["max_output_tokens"]
                cost = worst_case_cost(route, task.input_upper_tokens)
                grader_timeout = task.grader_timeout_seconds + manifest["bounds"]["grader_grace_seconds"]
                wall = manifest["bounds"]["cell_timeout_seconds"] + grader_timeout
                cells.append(
                    {
                        "sequence": sequence,
                        "repetition": repetition,
                        "task_id": task.task["id"],
                        "route_id": route["id"],
                        "provider": route["provider"],
                        "model": route["model"],
                        "prompt_sha256": task.prompt_sha256,
                        "prompt_bytes": len(task.prompt.encode("utf-8")),
                        "estimated_input_tokens": task.estimated_input_tokens,
                        "input_token_upper_bound": task.input_upper_tokens,
                        "max_output_tokens": route["max_output_tokens"],
                        "worst_case_tokens": tokens,
                        "worst_case_cost_usd": str(cost.quantize(Decimal("0.000001"), rounding=ROUND_UP)),
                        "worst_case_wall_seconds": wall,
                    }
                )
                token_reserve += tokens
                cost_reserve += cost
                time_reserve += wall
    bounds = manifest["bounds"]
    if token_reserve > bounds["aggregate_token_cap"]:
        raise PilotError(
            f"full matched plan needs {token_reserve} tokens but cap is {bounds['aggregate_token_cap']}"
        )
    if cost_reserve > bounds["aggregate_cost_usd_cap"]:
        raise PilotError(
            f"full matched plan needs ${cost_reserve:.6f} but cap is ${bounds['aggregate_cost_usd_cap']}"
        )
    if time_reserve > bounds["campaign_timeout_seconds"]:
        raise PilotError(
            f"full matched plan needs {time_reserve}s but cap is {bounds['campaign_timeout_seconds']}s"
        )
    return {
        "schema": "clawgauge.practical-coding-plan.v1",
        "campaign_id": manifest["campaign_id"],
        "claim_boundary": manifest["claim_boundary"],
        "rank_admissible": False,
        "route_ids": [route["id"] for route in manifest["routes"]],
        "task_ids": [task.task["id"] for task in tasks],
        "cells": cells,
        "cell_count": len(cells),
        "worst_case_token_reserve": token_reserve,
        "worst_case_cost_usd": str(cost_reserve.quantize(Decimal("0.000001"), rounding=ROUND_UP)),
        "worst_case_wall_seconds": time_reserve,
        "caps": {
            "aggregate_token_cap": bounds["aggregate_token_cap"],
            "aggregate_cost_usd_cap": str(bounds["aggregate_cost_usd_cap"]),
            "campaign_timeout_seconds": bounds["campaign_timeout_seconds"],
        },
    }


def read_limited(response: Any, maximum: int) -> bytes:
    payload = response.read(maximum + 1)
    if len(payload) > maximum:
        raise CallStateUnknown("provider response exceeded the hard body limit")
    return payload


class HardWallTimeout:
    """Interrupt a blocking provider request on the controller's main thread."""

    def __init__(self, seconds: int):
        self.seconds = seconds
        self.old_handler: Any = None
        self.old_timer: tuple[float, float] = (0.0, 0.0)

    def __enter__(self) -> None:
        if not hasattr(signal, "setitimer"):
            return
        self.old_handler = signal.getsignal(signal.SIGALRM)

        def expired(_signum: int, _frame: Any) -> None:
            raise TimeoutError("hard provider wall timeout")

        signal.signal(signal.SIGALRM, expired)
        self.old_timer = signal.setitimer(signal.ITIMER_REAL, self.seconds)

    def __exit__(self, _exc_type: Any, _exc: Any, _traceback: Any) -> None:
        if not hasattr(signal, "setitimer"):
            return
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, self.old_handler)
        if self.old_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, self.old_timer[0], self.old_timer[1])


def request_json(
    method: str,
    url: str,
    api_key: str,
    *,
    payload: dict[str, Any] | None,
    timeout: int,
    max_bytes: int,
) -> tuple[dict[str, Any], dict[str, str]]:
    body = None if payload is None else canonical(payload)
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "clawgauge-practical/1",
        },
    )
    try:
        with HardWallTimeout(timeout):
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = read_limited(response, max_bytes)
                headers = {
                    key.lower(): value
                    for key, value in response.headers.items()
                    if key.lower() in {"x-request-id", "request-id", "openai-processing-ms"}
                }
    except urllib.error.HTTPError as exc:
        # An accepted request may have consumed provider resources. Never retry
        # or continue without trustworthy usage.
        try:
            exc.read(min(max_bytes, 4096))
        except Exception:
            pass
        raise CallStateUnknown(f"provider returned HTTP {exc.code}; spend is unknown") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CallStateUnknown("provider request failed or timed out; spend is unknown") from exc
    try:
        decoded = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CallStateUnknown("provider returned non-JSON; spend is unknown") from exc
    if not isinstance(decoded, dict):
        raise CallStateUnknown("provider returned a non-object response; spend is unknown")
    return decoded, headers


def provider_worker_main() -> int:
    """Trusted child used so the parent can enforce a real process deadline."""
    try:
        envelope = json.loads(sys.stdin.buffer.read(1_000_001))
        if not isinstance(envelope, dict) or len(canonical(envelope)) > 1_000_000:
            raise PilotError("invalid provider worker envelope")
        key_env = envelope.get("api_key_env")
        if not isinstance(key_env, str) or not SAFE_ENV.fullmatch(key_env):
            raise PilotError("invalid provider worker key name")
        api_key = os.environ.get(key_env)
        if not api_key:
            raise PilotError("provider worker key is unavailable")
        response, headers = request_json(
            envelope["method"],
            envelope["url"],
            api_key,
            payload=envelope.get("payload"),
            timeout=int(envelope["timeout"]),
            max_bytes=int(envelope["max_bytes"]),
        )
        sys.stdout.buffer.write(canonical({"ok": True, "response": response, "headers": headers}))
        return 0
    except (PilotError, KeyError, TypeError, ValueError) as exc:
        sys.stdout.buffer.write(canonical({"ok": False, "error": str(exc)}))
        return 3
    except Exception:
        sys.stdout.buffer.write(canonical({"ok": False, "error": "provider worker failed closed"}))
        return 4


def request_json_isolated(
    method: str,
    url: str,
    route: dict[str, Any],
    api_key: str,
    *,
    payload: dict[str, Any] | None,
    timeout: int,
    max_bytes: int,
) -> tuple[dict[str, Any], dict[str, str]]:
    envelope = {
        "method": method,
        "url": url,
        "api_key_env": route["api_key_env"],
        "payload": payload,
        "timeout": timeout,
        "max_bytes": max_bytes,
    }
    worker_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        route["api_key_env"]: api_key,
    }
    for optional in ("SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy"):
        if optional in os.environ:
            worker_env[optional] = os.environ[optional]
    started = time.monotonic()
    try:
        completed = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--provider-worker"],
            input=canonical(envelope),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            env=worker_env,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        raise CallStateUnknown(
            f"provider request exceeded controller hard wall after {elapsed:.3f}s; spend is unknown"
        ) from exc
    if len(completed.stdout) > max_bytes + 500_000 or len(completed.stderr) > 64_000:
        raise CallStateUnknown("provider worker output exceeded its hard limit; spend is unknown")
    try:
        packet = json.loads(completed.stdout)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CallStateUnknown("provider worker returned invalid JSON; spend is unknown") from exc
    if completed.returncode != 0 or not isinstance(packet, dict) or packet.get("ok") is not True:
        reason = packet.get("error") if isinstance(packet, dict) else None
        raise CallStateUnknown(reason if isinstance(reason, str) else "provider worker failed; spend is unknown")
    response = packet.get("response")
    headers = packet.get("headers")
    if not isinstance(response, dict) or not isinstance(headers, dict):
        raise CallStateUnknown("provider worker response shape was invalid; spend is unknown")
    return response, headers


def model_preflight(route: dict[str, Any], api_key: str, bounds: dict[str, Any]) -> dict[str, Any]:
    url = route["base_url"] + "/models/" + urllib.parse.quote(route["model"], safe="")
    response, headers = request_json_isolated(
        "GET",
        url,
        route,
        api_key,
        payload=None,
        timeout=bounds["preflight_timeout_seconds"],
        max_bytes=min(bounds["response_body_max_bytes"], 256_000),
    )
    if response.get("id") != route["model"]:
        raise PilotError(f"model preflight did not bind exact route {route['id']}")
    return {"route_id": route["id"], "model": response["id"], "headers": headers, "status": "exact"}


def extract_output_text(response: dict[str, Any]) -> str:
    direct = response.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct
    pieces: list[str] = []
    output = response.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            for content in item.get("content", []) if isinstance(item.get("content"), list) else []:
                if isinstance(content, dict) and content.get("type") in {"output_text", "text"}:
                    text = content.get("text")
                    if isinstance(text, str):
                        pieces.append(text)
    if not pieces:
        raise CallStateUnknown("provider response has no output text; spend is unknown")
    return "".join(pieces)


def normalize_usage(response: dict[str, Any]) -> dict[str, int]:
    usage = response.get("usage")
    if not isinstance(usage, dict):
        raise CallStateUnknown("provider response lacks usage; spend is unknown")
    input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
    output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
    if not isinstance(input_tokens, int) or input_tokens < 0:
        raise CallStateUnknown("provider input usage is missing or invalid")
    if not isinstance(output_tokens, int) or output_tokens < 0:
        raise CallStateUnknown("provider output usage is missing or invalid")
    cached = 0
    details = usage.get("input_tokens_details", usage.get("prompt_tokens_details", {}))
    if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
        cached = details["cached_tokens"]
    if cached < 0 or cached > input_tokens:
        raise CallStateUnknown("provider cached-token usage is invalid")
    total = usage.get("total_tokens", input_tokens + output_tokens)
    if not isinstance(total, int) or total != input_tokens + output_tokens:
        raise CallStateUnknown("provider total-token usage is inconsistent")
    output_details = usage.get("output_tokens_details", usage.get("completion_tokens_details", {}))
    reasoning = output_details.get("reasoning_tokens", 0) if isinstance(output_details, dict) else 0
    if not isinstance(reasoning, int) or reasoning < 0 or reasoning > output_tokens:
        raise CallStateUnknown("provider reasoning-token usage is invalid")
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "output_tokens": output_tokens,
        "reasoning_output_tokens": reasoning,
        "total_tokens": total,
    }


def observed_cost(route: dict[str, Any], usage: dict[str, int]) -> Decimal:
    uncached = usage["input_tokens"] - usage["cached_input_tokens"]
    return (
        Decimal(uncached) * route["input_usd_per_million"]
        + Decimal(usage["cached_input_tokens"]) * route["cached_input_usd_per_million"]
        + Decimal(usage["output_tokens"]) * route["output_usd_per_million"]
    ) / Decimal(1_000_000)


def provider_reported_cost(response: dict[str, Any]) -> Decimal | None:
    usage = response.get("usage")
    if not isinstance(usage, dict):
        return None
    ticks = usage.get("cost_in_usd_ticks")
    if isinstance(ticks, int) and not isinstance(ticks, bool) and ticks >= 0:
        return Decimal(ticks) / Decimal(10_000_000_000)
    nano = usage.get("cost_in_nano_usd")
    if isinstance(nano, int) and not isinstance(nano, bool) and nano >= 0:
        return Decimal(nano) / Decimal(1_000_000_000)
    return None


def invoke_model(
    route: dict[str, Any], api_key: str, prompt: str, bounds: dict[str, Any]
) -> tuple[dict[str, Any], str, dict[str, int], Decimal, Decimal | None, float, dict[str, str]]:
    request_payload = {
        "model": route["model"],
        "input": prompt,
        "max_output_tokens": route["max_output_tokens"],
        "reasoning": {"effort": "low"},
        "store": False,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "clawgauge_candidate_export",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "files": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "path": {"type": "string"},
                                    "content": {"type": "string"},
                                },
                                "required": ["path", "content"],
                                "additionalProperties": False,
                            },
                        },
                        "summary": {"type": "string"},
                    },
                    "required": ["files", "summary"],
                    "additionalProperties": False,
                },
            }
        },
    }
    started = time.monotonic()
    response, headers = request_json_isolated(
        "POST",
        route["base_url"] + "/responses",
        route,
        api_key,
        payload=request_payload,
        timeout=bounds["cell_timeout_seconds"],
        max_bytes=bounds["response_body_max_bytes"],
    )
    elapsed = time.monotonic() - started
    if response.get("model") != route["model"]:
        raise CallStateUnknown(f"response model did not match exact route {route['id']}")
    if response.get("status") not in {None, "completed"}:
        raise CallStateUnknown("provider response was not completed; spend is unknown")
    echoed_max = response.get("max_output_tokens")
    if echoed_max is not None and echoed_max != route["max_output_tokens"]:
        raise CallStateUnknown("provider did not echo the requested output limit; spend is unknown")
    usage = normalize_usage(response)
    text = extract_output_text(response)
    return response, text, usage, observed_cost(route, usage), provider_reported_cost(response), elapsed, headers


def parse_candidate(text: str) -> tuple[dict[str, str], str]:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1])
            if stripped.lstrip().startswith("json"):
                stripped = stripped.lstrip()[4:].lstrip("\n")
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise PilotError("model output is not one JSON object") from exc
    value = strict_object(value, {"files", "summary"}, set(), "candidate output")
    files = value["files"]
    if isinstance(files, dict):
        entries = list(files.items())  # Backward-compatible with pre-schema evidence.
    elif isinstance(files, list) and files:
        entries = []
        for index, item in enumerate(files):
            item = strict_object(item, {"path", "content"}, set(), f"candidate files[{index}]")
            entries.append((item["path"], item["content"]))
    else:
        raise PilotError("candidate files must be a nonempty array")
    normalized: dict[str, str] = {}
    for path, content in entries:
        if not safe_relative(path) or not isinstance(content, str) or "\x00" in content:
            raise PilotError("candidate contains an unsafe path or non-text content")
        if path in normalized:
            raise PilotError(f"candidate repeats a changed path: {path}")
        normalized[path] = content
    if not isinstance(value["summary"], str):
        raise PilotError("candidate summary must be text")
    return normalized, value["summary"]


def validate_export_contract(task: dict[str, Any], files: dict[str, str]) -> None:
    contract = task["candidate_output_contract"]
    allowed = contract.get("allowed_globs")
    groups = contract.get("required_artifact_groups")
    if not isinstance(allowed, list) or not allowed or not isinstance(groups, list) or not groups:
        raise PilotError("invalid candidate output contract")
    if len(files) > int(contract.get("max_changed_files", 0)):
        raise PilotError("candidate changed too many files")
    total = 0
    for path, content in files.items():
        if not any(fnmatch.fnmatchcase(path, pattern) for pattern in allowed):
            raise PilotError(f"candidate path is outside allowlist: {path}")
        size = len(content.encode("utf-8"))
        if size > int(contract.get("max_file_bytes", 0)):
            raise PilotError(f"candidate file is too large: {path}")
        total += size
    if total > int(contract.get("max_total_changed_bytes", 0)):
        raise PilotError("candidate export is too large")
    if not any(all(path in files for path in group) for group in groups):
        raise PilotError("candidate misses every required artifact group")


def write_export(root: Path, files: dict[str, str]) -> None:
    root.mkdir(parents=True, exist_ok=False)
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def write_candidate_workspace(task: PreparedTask, root: Path, changed_files: dict[str, str]) -> None:
    """Reconstruct the frozen public case, then overlay detached candidate changes."""
    root.mkdir(parents=True, exist_ok=False)
    source_hashes = task.task["source_case_hashes"]
    for relative in task.task["case_files"]:
        if not safe_relative(relative):
            raise PilotError(f"unsafe frozen case path: {relative}")
        source = task.case_root / relative
        if not source.is_file() or source.is_symlink() or sha256_file(source) != source_hashes[relative]:
            raise PilotError(f"frozen case drift during export: {task.task['id']}:{relative}")
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for relative, content in changed_files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def grade_export(prepared: PreparedTask, export_root: Path, cell_root: Path, grace: int) -> dict[str, Any]:
    # Never import or execute candidate code on the host, including OAuth ingestion.
    from isolated_practical_grader import grade
    return grade(prepared, export_root, cell_root, grace)


def safe_cell_name(cell: dict[str, Any]) -> str:
    return f"{cell['sequence']:02d}-{cell['route_id']}-{cell['task_id']}-r{cell['repetition']}"


def protected_keys(manifest: dict[str, Any]) -> dict[str, str]:
    keys: dict[str, str] = {}
    for route in manifest["routes"]:
        value = os.environ.get(route["api_key_env"])
        if not value:
            raise PilotError(f"missing protected environment binding: {route['api_key_env']}")
        keys[route["id"]] = value
    return keys


def preflight_routes(manifest: dict[str, Any], keys: dict[str, str]) -> list[dict[str, Any]]:
    return [
        model_preflight(route, keys[route["id"]], manifest["bounds"])
        for route in manifest["routes"]
    ]


def execute_campaign(
    manifest: dict[str, Any],
    tasks: list[PreparedTask],
    plan: dict[str, Any],
    run_dir: Path,
) -> dict[str, Any]:
    if run_dir.exists():
        raise PilotError("run_dir already exists; live runs are one-shot")
    run_dir.mkdir(parents=True)
    manifest_snapshot = json.loads(json.dumps(manifest, default=str))
    write_json(run_dir / "MANIFEST.json", manifest_snapshot)
    write_json(run_dir / "PLAN.json", plan)
    project_root = Path(__file__).resolve().parents[1]
    task_manifest_path = resolve_manifest_path(project_root, manifest["task_manifest"], "task_manifest")
    write_json(
        run_dir / "SOURCE-PINS.json",
        {
            "schema": "clawgauge.practical-source-pins.v1",
            "runner_sha256": sha256_file(Path(__file__).resolve()),
            "manifest_sha256": sha256_bytes(canonical(manifest_snapshot)),
            "plan_sha256": sha256_bytes(canonical(plan)),
            "task_manifest_path": str(task_manifest_path),
            "task_manifest_sha256": sha256_file(task_manifest_path),
            "python": sys.version.split()[0],
            "python_executable": str(Path(sys.executable).resolve()),
            "routes": [
                {"id": route["id"], "provider": route["provider"], "model": route["model"], "base_url": route["base_url"]}
                for route in manifest["routes"]
            ],
            "tasks": [
                {
                    "id": task.task["id"],
                    "prompt_sha256": task.prompt_sha256,
                    "grader_tree_sha256": task.task["grader_tree_sha256"],
                    "source_case_hashes": task.task["source_case_hashes"],
                }
                for task in tasks
            ],
        },
    )
    task_by_id = {task.task["id"]: task for task in tasks}
    route_by_id = {route["id"]: route for route in manifest["routes"]}
    bounds = manifest["bounds"]
    keys = protected_keys(manifest)
    # Every route binds exactly before any scored call. A preflight failure makes
    # the whole matched pilot zero-call.
    preflights = preflight_routes(manifest, keys)
    write_json(run_dir / "PREFLIGHT.json", {"routes": preflights, "status": "passed"})

    started = time.monotonic()
    totals = {
        "tokens": 0,
        "estimated_cost": Decimal(0),
        "provider_reported_cost": Decimal(0),
        "accounted_cost": Decimal(0),
        "calls": 0,
    }
    results: list[dict[str, Any]] = []
    status = "complete"
    stop_reason: str | None = None
    for cell in plan["cells"]:
        route = route_by_id[cell["route_id"]]
        task = task_by_id[cell["task_id"]]
        cell_root = run_dir / "cells" / safe_cell_name(cell)
        cell_root.mkdir(parents=True)
        remaining_wall = bounds["campaign_timeout_seconds"] - (time.monotonic() - started)
        reservation_cost = Decimal(cell["worst_case_cost_usd"])
        if (
            totals["tokens"] + cell["worst_case_tokens"] > bounds["aggregate_token_cap"]
            or totals["accounted_cost"] + reservation_cost > bounds["aggregate_cost_usd_cap"]
            or remaining_wall < cell["worst_case_wall_seconds"]
        ):
            status = "safe_stop"
            stop_reason = "pre_call_budget_admission_failed"
            break
        record: dict[str, Any] = {
            **cell,
            "status": "running",
            "rank_admissible": False,
            "budget_before": {
                "observed_tokens": totals["tokens"],
                "accounted_cost_usd": str(totals["accounted_cost"]),
                "remaining_wall_seconds": round(remaining_wall, 3),
            },
        }
        write_json(cell_root / "cell.json", record)
        try:
            response, output_text, usage, estimated_cost, reported_cost, elapsed, headers = invoke_model(
                route, keys[route["id"]], task.prompt, bounds
            )
        except CallStateUnknown as exc:
            record.update({"status": "nq", "score": None, "reason": str(exc)})
            write_json(cell_root / "cell.json", record)
            results.append(record)
            status = "safe_stop_unknown_spend"
            stop_reason = "provider_call_state_or_spend_unknown"
            break

        totals["calls"] += 1
        totals["tokens"] += usage["total_tokens"]
        totals["estimated_cost"] += estimated_cost
        if reported_cost is not None:
            totals["provider_reported_cost"] += reported_cost
        accounted_cost = max(estimated_cost, reported_cost or Decimal(0))
        totals["accounted_cost"] += accounted_cost
        record.update(
            {
                "provider_response_id": response.get("id"),
                "observed_model": response.get("model"),
                "request_headers": headers,
                "usage": usage,
                "estimated_cost_usd": str(estimated_cost.quantize(Decimal("0.000001"), rounding=ROUND_UP)),
                "provider_reported_cost_usd": (
                    str(reported_cost.quantize(Decimal("0.000001"), rounding=ROUND_UP))
                    if reported_cost is not None else None
                ),
                "accounted_cost_usd": str(accounted_cost.quantize(Decimal("0.000001"), rounding=ROUND_UP)),
                "billed_cost_usd": None,
                "model_elapsed_seconds": round(elapsed, 3),
                "model_output_sha256": sha256_bytes(output_text.encode("utf-8")),
            }
        )
        (cell_root / "model-output.txt").write_text(output_text, encoding="utf-8")
        if (
            usage["input_tokens"] > cell["input_token_upper_bound"]
            or usage["output_tokens"] > cell["max_output_tokens"]
            or totals["tokens"] > bounds["aggregate_token_cap"]
            or totals["accounted_cost"] > bounds["aggregate_cost_usd_cap"]
        ):
            record.update({"status": "nq", "score": None, "reason": "provider_budget_contract_breach"})
            write_json(cell_root / "cell.json", record)
            results.append(record)
            status = "safe_stop_budget_breach"
            stop_reason = "provider_usage_exceeded_hard_reservation"
            break

        try:
            files, summary = parse_candidate(output_text)
            validate_export_contract(task.task, files)
            export_root = cell_root / "export"
            write_candidate_workspace(task, export_root, files)
            grade = grade_export(task, export_root, cell_root, bounds["grader_grace_seconds"])
            record.update(
                {
                    "status": "graded" if grade["status"] in {"pass", "fail"} else "nq",
                    "score": grade["score"],
                    "candidate_summary": summary,
                    "changed_files": sorted(files),
                    "export_sha256": sha256_bytes(
                        canonical({path: sha256_bytes(content.encode("utf-8")) for path, content in sorted(files.items())})
                    ),
                    "grade": grade,
                }
            )
            if grade["status"] == "nq":
                status = "safe_stop_grader_nq"
                stop_reason = "external_grader_not_qualified"
        except PilotError as exc:
            record.update(
                {
                    "status": "graded",
                    "score": 0.0,
                    "reason": "invalid_candidate_export",
                    "candidate_error": str(exc),
                }
            )
        write_json(cell_root / "cell.json", record)
        results.append(record)
        if status != "complete":
            break

    for key in list(keys):
        keys[key] = ""
    per_route: dict[str, dict[str, Any]] = {}
    for route in manifest["routes"]:
        rows = [row for row in results if row["route_id"] == route["id"]]
        scores = [row["score"] for row in rows if isinstance(row.get("score"), (int, float))]
        per_route[route["id"]] = {
            "model": route["model"],
            "attempted_cells": len(rows),
            "scored_cells": len(scores),
            "passes": sum(1 for score in scores if score == 1.0),
            "mean_score": (sum(scores) / len(scores)) if scores else None,
            "tokens": sum((row.get("usage") or {}).get("total_tokens", 0) for row in rows),
            "estimated_cost_usd": str(
                sum((Decimal(row.get("estimated_cost_usd", "0")) for row in rows), Decimal(0))
            ),
            "provider_reported_cost_usd": str(
                sum(
                    (Decimal(row["provider_reported_cost_usd"]) for row in rows if row.get("provider_reported_cost_usd") is not None),
                    Decimal(0),
                )
            ),
            "accounted_cost_usd": str(
                sum((Decimal(row.get("accounted_cost_usd", "0")) for row in rows), Decimal(0))
            ),
        }
    outcome = {
        "schema": RESULT_SCHEMA,
        "campaign_id": manifest["campaign_id"],
        "status": status,
        "stop_reason": stop_reason,
        "claim_boundary": manifest["claim_boundary"],
        "rank_admissible": False,
        "automatic_retries": 0,
        "planned_cells": plan["cell_count"],
        "attempted_cells": len(results),
        "completed_calls": totals["calls"],
        "observed_total_tokens": totals["tokens"],
        "estimated_total_cost_usd": str(
            totals["estimated_cost"].quantize(Decimal("0.000001"), rounding=ROUND_UP)
        ),
        "provider_reported_total_cost_usd": str(
            totals["provider_reported_cost"].quantize(Decimal("0.000001"), rounding=ROUND_UP)
        ),
        "accounted_total_cost_usd": str(
            totals["accounted_cost"].quantize(Decimal("0.000001"), rounding=ROUND_UP)
        ),
        "billed_total_cost_usd": None,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "routes": per_route,
        "cells": results,
    }
    write_json(run_dir / "OUTCOME.json", outcome)
    (run_dir / "SUMMARY.md").write_text(render_summary(outcome), encoding="utf-8")
    return outcome


def render_summary(outcome: dict[str, Any]) -> str:
    lines = [
        "# Practical coding pilot",
        "",
        f"- Status: **{outcome['status']}**",
        f"- Calls: {outcome['completed_calls']}/{outcome['planned_cells']}",
        f"- Observed tokens: {outcome['observed_total_tokens']}",
        f"- Estimated API cost: ${outcome['estimated_total_cost_usd']}",
        f"- Provider-reported cost: ${outcome['provider_reported_total_cost_usd']}",
        f"- Accounted cost: ${outcome['accounted_total_cost_usd']}",
        f"- Independent billed cost: {'unavailable' if outcome['billed_total_cost_usd'] is None else outcome['billed_total_cost_usd']}",
        f"- Elapsed: {outcome['elapsed_seconds']} seconds",
        f"- Stop reason: {outcome['stop_reason'] or 'none'}",
        "- Rank admissible: **no**",
        "",
        "| Route | Task | Status | Score | Tokens | Model seconds | Estimated cost |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for row in outcome["cells"]:
        usage = row.get("usage") or {}
        score = row.get("score")
        lines.append(
            "| {route} | {task} | {status} | {score} | {tokens} | {elapsed} | ${cost} |".format(
                route=row["route_id"],
                task=row["task_id"],
                status=row["status"],
                score="NQ" if score is None else f"{score:.1f}",
                tokens=usage.get("total_tokens", "NQ"),
                elapsed=row.get("model_elapsed_seconds", "NQ"),
                cost=row.get("estimated_cost_usd", "NQ"),
            )
        )
    lines.extend(["", "## Claim boundary", "", outcome["claim_boundary"], ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--armed", action="store_true")
    parser.add_argument("--route-id", action="append", default=[])
    args = parser.parse_args()
    try:
        project_root = Path(__file__).resolve().parents[1]
        manifest = load_manifest(args.manifest.resolve())
        if (args.execute or args.preflight_only) and any(route["provider"] != "mock" for route in manifest["routes"]):
            raise PilotError(
                "metered provider profiles are disabled by owner policy; use run_oauth_coding_pilot.py "
                "with exact openai/gpt-6-sol through the Codex ChatGPT OAuth runtime"
            )
        validate_controller_runtime(manifest, project_root)
        if args.route_id:
            if len(set(args.route_id)) != len(args.route_id):
                raise PilotError("--route-id values must be unique")
            requested = set(args.route_id)
            available = {route["id"] for route in manifest["routes"]}
            if not requested <= available:
                raise PilotError(f"unknown --route-id values: {sorted(requested - available)}")
            manifest["routes"] = [route for route in manifest["routes"] if route["id"] in requested]
            manifest["claim_boundary"] += " Route-subset execution only; no matched-route comparison."
        tasks, _, _ = prepare_tasks(manifest, project_root)
        plan = build_plan(manifest, tasks)
        if args.preflight_only:
            if args.execute:
                raise PilotError("--preflight-only and --execute are mutually exclusive")
            keys = protected_keys(manifest)
            preflights = preflight_routes(manifest, keys)
            for key in list(keys):
                keys[key] = ""
            print(json.dumps({"status": "passed", "candidate_calls": 0, "routes": preflights}, indent=2, sort_keys=True))
            return 0
        if not args.execute:
            print(json.dumps(plan, indent=2, sort_keys=True))
            return 0
        if not args.armed:
            raise PilotError("live execution requires both --execute and --armed")
        if args.run_dir is None:
            raise PilotError("live execution requires --run-dir")
        outcome = execute_campaign(manifest, tasks, plan, args.run_dir.resolve())
        print(json.dumps(outcome, indent=2, sort_keys=True))
        return 0 if outcome["status"] == "complete" else 2
    except (PilotError, json.JSONDecodeError, OSError) as exc:
        print(f"clawgauge practical pilot blocked: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if sys.argv[1:] == ["--provider-worker"]:
        raise SystemExit(provider_worker_main())
    raise SystemExit(main())
