#!/usr/bin/env python3
"""Report-or-error backstop. The existing scheduler owns timing and delivery."""
import argparse
import json
import os
from pathlib import Path
import re
import uuid
from datetime import datetime, timedelta, timezone

def atomic(path, value):
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    os.replace(tmp, path)

def read(path):
    return json.loads(path.read_text())

def contained(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("artifact outside run directory")
    return path

def load(path, expected):
    data = read(path)
    if data["version"] != 1 or data["run_id"] != expected:
        raise ValueError("wrong run")
    seats = data["seats"]
    if not 1 <= len(seats) <= 3 or len({s["name"] for s in seats}) != len(seats):
        raise ValueError("invalid seats")
    return data

def saved(root, data, seat):
    try:
        path = contained(root, seat["report"])
        if path.stat().st_size > 1000000:
            return False
        report = path.read_text()
        header = f'RUN {data["run_id"]}\nSEAT {seat["name"]}\n'
        end = f'END {seat["marker"]}'
        return (report.startswith(header) and report.rstrip().endswith(end)
                and bool(report[len(header):].rsplit(end, 1)[0].strip()))
    except (OSError, ValueError, KeyError):
        return False

def valid_receipt(data, envelope):
    route = data["delivery"]
    if not isinstance(envelope, dict) or envelope.get("run_id") != data["run_id"]:
        return False
    try:
        sent = datetime.fromisoformat(envelope["sent_at"].replace("Z", "+00:00"))
        if not datetime.fromisoformat(data["created_at"]) <= sent <= datetime.now(timezone.utc):
            return False
        if not isinstance(envelope["message"], str) or not envelope["message"].strip():
            return False
        receipt = envelope["response"]
        if isinstance(receipt, str):
            receipt = json.loads(receipt)
        if not isinstance(receipt, dict) or not isinstance(receipt.get("receipt", {}), dict):
            return False
        return (receipt.get("ok") is True and bool(receipt.get("messageId"))
                and str(receipt.get("chatId")) == str(route["chat_id"])
                and str(receipt.get("receipt", {}).get("threadId") or "")
                == str(route.get("thread_id") or ""))
    except (KeyError, ValueError, TypeError):
        return False

def completed(root, data):
    try:
        result = read(root / "delivery.json")
        return (result["run_id"] == data["run_id"]
                and result["outcome"] in ("complete", "partial", "failed", "cancelled")
                and valid_receipt(data, result["receipt"])
                and result["receipt"]["message"] == (root / "final.md").read_text())
    except (OSError, ValueError, KeyError, TypeError):
        return False

def check(path, expected):
    prefix = "Think Tank deadline check"
    try:
        data = load(path, expected)
        if data.get("test"):
            prefix = "Think Tank safety-net TEST"
        if completed(path.parent, data):
            return "NO_REPLY"
        count = sum(saved(path.parent, data, seat) for seat in data["seats"])
        return (f"{prefix}: no confirmed final delivery. "
                f'{count}/{len(data["seats"])} seat reports saved. '
                "This run is incomplete, not a successful panel. "
                "Saved work is retained; the contributor must recover it before retrying reviewers.")
    except (OSError, ValueError, KeyError, TypeError):
        return (f"{prefix}: the run record is missing or invalid. "
                "Completion cannot be verified. This is an explicit failure, not a successful panel.")

def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("directory", type=Path)
    init.add_argument("--seat", action="append", required=True)
    init.add_argument("--seconds", type=int, default=600)
    init.add_argument("--chat-id", required=True)
    init.add_argument("--thread-id", default="")
    init.add_argument("--account", required=True)
    init.add_argument("--test", action="store_true")
    for name in ("check", "receipt"):
        command = commands.add_parser(name)
        command.add_argument("manifest", type=Path)
        command.add_argument("--run-id", required=True)
        if name == "receipt":
            command.add_argument("--receipt-file", type=Path, required=True)
            command.add_argument("--outcome", choices=["complete", "partial", "failed", "cancelled"], required=True)
    args = parser.parse_args()
    if args.command == "init":
        if (not 1 <= len(args.seat) <= 3 or len(set(args.seat)) != len(args.seat)
                or not all(re.fullmatch(r"[a-z][a-z0-9-]{0,40}", s) for s in args.seat)
                or args.seconds < 1):
            parser.error("require 1-3 distinct safe seat names and positive budget")
        args.directory.mkdir(parents=True, exist_ok=False)
        now = datetime.now(timezone.utc)
        data = dict(version=1, run_id=uuid.uuid4().hex, created_at=now.isoformat(),
                    deadline=(now + timedelta(seconds=args.seconds)).isoformat(),
                    test=args.test, delivery=dict(channel="telegram", account_id=args.account,
                    chat_id=args.chat_id, thread_id=args.thread_id),
                    seats=[dict(name=s, report=s + ".md", marker=uuid.uuid4().hex,
                                run_handle=None) for s in args.seat])
        atomic(args.directory / "manifest.json", data)
        print(json.dumps(data))
    elif args.command == "check":
        print(check(args.manifest, args.run_id))
    else:
        data = load(args.manifest, args.run_id)
        receipt = read(args.receipt_file)
        if (not valid_receipt(data, receipt)
                or receipt["message"] != (args.manifest.parent / "final.md").read_text()):
            raise ValueError("receipt must match this run, destination, send time and final report")
        if args.outcome == "complete":
            if not all(saved(args.manifest.parent, data, s) for s in data["seats"]):
                raise ValueError("complete requires every saved report")
        atomic(args.manifest.parent / "delivery.json",
               dict(run_id=args.run_id, outcome=args.outcome, receipt=receipt))
        print("Recorded confirmed delivery")

if __name__ == "__main__":
    main()
