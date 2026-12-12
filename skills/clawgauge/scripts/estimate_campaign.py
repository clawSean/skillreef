#!/usr/bin/env python3
"""Frozen 507-cell provider-free campaign budget preview; never authorizes calls.

Absent, stale, unsealed, or incomplete assumptions yield NQ with null cost/time.
A valid host-sealed assumption set is an inactive design estimate only.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import random
import stat
from typing import Any

try:
    from . import generalized_campaign as campaign
except ImportError:  # direct CLI execution
    import generalized_campaign as campaign

SCHEMA = "clawgauge.campaign-cost-assumptions.v1"
REPORT_SCHEMA = "clawgauge.campaign-budget-preview.v1"
STRATA = {"python-operational-screen", "python-reliability", "typescript-separate"}


def finite_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def private_key(path: Path) -> bytes:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("seal key must be a private regular unlinked file")
    key = path.read_bytes()
    if len(key) < 32:
        raise ValueError("seal key must contain at least 32 bytes")
    return key


def parse_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("assumption validity timestamps missing")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("assumption timestamps require timezone")
    return result.astimezone(timezone.utc)


def load_assumptions(path: Path, key_path: Path, plan: dict) -> tuple[dict, str]:
    raw = path.read_bytes()
    assumptions = json.loads(raw)
    if not isinstance(assumptions, dict) or not isinstance(assumptions.get("mac"), str):
        raise ValueError("assumptions require host seal")
    payload = {k: v for k, v in assumptions.items() if k != "mac"}
    expected = hmac.new(private_key(key_path), campaign.canonical(payload), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(assumptions["mac"], expected):
        raise ValueError("assumption seal invalid")
    if payload.get("schema") != SCHEMA or payload.get("protocol_sha256") != campaign.FROZEN_PROTOCOL_SHA256 or \
            payload.get("plan_sha256") != campaign.plan_hash(plan) or payload.get("producer") != "trusted-budget-observer":
        raise ValueError("assumptions stale or not bound to exact frozen plan")
    issued, expires, now = parse_time(payload.get("issued_at")), parse_time(payload.get("expires_at")), datetime.now(timezone.utc)
    if not issued <= now < expires or expires - issued > timedelta(days=30):
        raise ValueError("assumptions expired, future-issued, or overlong")
    budget = payload.get("budget")
    if not isinstance(budget, dict) or set(budget) != {"currency_cap_usd", "token_cap", "wall_seconds_cap"} or \
            not finite_number(budget["currency_cap_usd"]) or \
            type(budget["token_cap"]) is not int or budget["token_cap"] <= 0 or \
            type(budget["wall_seconds_cap"]) is not int or budget["wall_seconds_cap"] <= 0:
        raise ValueError("explicit currency/token/time caps required")
    routes = set(plan["routes"])
    route_prices = payload.get("route_prices")
    if not isinstance(route_prices, dict) or set(route_prices) != routes:
        raise ValueError("all exact route prices required")
    for route, price in route_prices.items():
        if not isinstance(price, dict) or set(price) != {"input_usd_per_million", "output_usd_per_million", "source"} or \
                not finite_number(price["input_usd_per_million"]) or not finite_number(price["output_usd_per_million"]):
            raise ValueError("invalid exact route price: " + route)
        source = price["source"]
        if not isinstance(source, dict) or set(source) != {"path", "sha256"}:
            raise ValueError("price source must be byte pinned")
        campaign.safe_ref(campaign.ROOT, source)
    cell_assumptions = payload.get("route_stratum_assumptions")
    required = {route + "|" + stratum for route in routes for stratum in STRATA}
    if not isinstance(cell_assumptions, dict) or set(cell_assumptions) != required:
        raise ValueError("all 39 exact route/stratum assumptions required")
    for key, row in cell_assumptions.items():
        if not isinstance(row, dict) or set(row) != {"input_tokens_cap", "output_tokens_cap", "wall_seconds_cap", "wall_samples_seconds"} or \
                any(type(row[x]) is not int or row[x] <= 0 for x in ("input_tokens_cap", "output_tokens_cap", "wall_seconds_cap")) or \
                not isinstance(row["wall_samples_seconds"], list) or len(row["wall_samples_seconds"]) < 20 or \
                any(not finite_number(x) or x > row["wall_seconds_cap"] for x in row["wall_samples_seconds"]):
            raise ValueError("invalid sealed token/time assumptions: " + key)
    return payload, hashlib.sha256(raw).hexdigest()


def preview(plan: dict, assumptions: dict | None, assumption_hash: str | None, reason: str | None) -> dict:
    cells = plan["cells"]
    counts = dict(sorted(Counter(c["route"] for c in cells).items()))
    base = {"schema": REPORT_SCHEMA, "plan_sha256": campaign.plan_hash(plan),
            "protocol_sha256": campaign.FROZEN_PROTOCOL_SHA256,
            "cells_planned": len(cells), "route_cell_counts": counts,
            "automatic_retries": 0, "retry_method": "no automatic retry; every failed cell remains spent",
            "p90_method": "deterministic 10000-draw empirical convolution of all 507 serial cell durations; not sum of marginal p90s",
            "candidate_calls_executed": 0, "authorized_candidate_calls": 0,
            "rank_admissible": False, "assumptions_sha256": assumption_hash,
            "budget_authorized": False, "status": "not_qualified" if reason else "inactive_preview",
            "nq_reasons": [reason] if reason else [], "cost_cap_usd": None,
            "token_cap": None, "expected_wall_seconds": None, "p90_wall_seconds": None,
            "within_sealed_budget": None}
    if len(cells) != 507 or len(counts) != 13 or set(counts.values()) != {39}:
        raise ValueError("frozen 507-cell route coverage drift")
    if assumptions is None:
        return base
    prices = assumptions["route_prices"]
    groups = assumptions["route_stratum_assumptions"]
    token_total = 0
    cost_total = 0.0
    empirical: list[list[float]] = []
    for cell in cells:
        route = cell["route"]
        row = groups[route + "|" + cell["stratum"]]
        price = prices[route]
        token_total += row["input_tokens_cap"] + row["output_tokens_cap"]
        cost_total += (row["input_tokens_cap"] * price["input_usd_per_million"] +
                       row["output_tokens_cap"] * price["output_usd_per_million"]) / 1_000_000
        empirical.append(row["wall_samples_seconds"])
    expected = sum(sum(xs) / len(xs) for xs in empirical)
    rng = random.Random(int(campaign.plan_hash(plan)[:16], 16) ^ int(assumption_hash[:16], 16))
    totals = sorted(sum(xs[rng.randrange(len(xs))] for xs in empirical) for _ in range(10_000))
    p90 = totals[8999]
    budget = assumptions["budget"]
    within = (cost_total <= budget["currency_cap_usd"] and token_total <= budget["token_cap"]
              and p90 <= budget["wall_seconds_cap"])
    return {**base, "status": "inactive_preview" if within else "not_qualified",
            "nq_reasons": [] if within else ["sealed_budget_cap_exceeded"],
            "cost_cap_usd": round(cost_total, 6), "token_cap": token_total,
            "expected_wall_seconds": round(expected, 3), "p90_wall_seconds": round(p90, 3),
            "sealed_budget": budget, "within_sealed_budget": within}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assumptions", type=Path)
    parser.add_argument("--seal-key-file", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--overwrite", action="store_true", help="deliberately replace an existing report")
    args = parser.parse_args()
    protocol = campaign.load_protocol()
    plan = campaign.build_plan(protocol)
    assumptions = assumption_hash = None
    reason = "sealed_pricing_token_time_assumptions_missing"
    if args.assumptions or args.seal_key_file:
        if args.assumptions is None or args.seal_key_file is None:
            reason = "assumption_or_seal_key_missing"
        else:
            try:
                assumptions, assumption_hash = load_assumptions(args.assumptions, args.seal_key_file, plan)
                reason = None
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, campaign.GateError):
                reason = "sealed_assumptions_invalid_or_stale"
    result = preview(plan, assumptions, assumption_hash, reason)
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w" if args.overwrite else "x", encoding="utf-8") as report:
            report.write(rendered)
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
