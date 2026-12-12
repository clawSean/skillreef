#!/usr/bin/env python3
"""Opt-in disposable Apple Container proof of the inactive OpenClaw SSH adapter."""
from __future__ import annotations

import hashlib
import concurrent.futures
import json
import os
import secrets
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = json.loads((HERE / "fixtures/openclaw_ssh_2026_9_6_shapes.json").read_text())
OUT = HERE.parent / "runs/20260929T1358-capability-expansion/v2-openclaw-cell-autobind-proof.json"
SSH = ["/usr/bin/ssh", "-F", "/dev/null", "-T", "-p", "22", "-i",
       "~/Library/Application Support/crabbox/testboxes/cbx_981609ec9069/id_ed25519",
       "-o", "IdentitiesOnly=yes",
       "-o", "UserKnownHostsFile=~/projects/clawosseum/artifacts/containment/clawosseum-ssh.known_hosts",
       "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
       "-o", "BatchMode=yes", "crabbox@192.168.64.2"]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ssh(command: str, data: bytes | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run([*SSH, command], input=data, capture_output=True, timeout=timeout)


def must(result: subprocess.CompletedProcess, context: str, expect: int = 0) -> bytes:
    if result.returncode != expect:
        raise AssertionError(f"{context}: rc={result.returncode}, stderr={result.stderr.decode(errors='replace')[-1000:]}")
    return result.stdout


def remote(helper: str, action: str, parent: str, root: str | None = None) -> dict:
    args = ["/usr/bin/python3", "-I", helper, action, "--parent", parent]
    if root:
        args += ["--runtime-root", root]
    return json.loads(must(ssh(shlex.join(args)), action))


def shell_escape(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def exec_shape(root: str, suffix: str, command: str) -> tuple[str, str, str, str]:
    directory = "/tmp/openclaw-sandbox-exec-" + suffix
    payload = f"cd {shell_escape(root + '/workspace')} && {command}"
    remote_command = " ".join(shell_escape(x) for x in ("/bin/sh", "-c", payload))
    script = "\n".join(("#!/bin/sh", "set -e", f"rm -rf -- {shell_escape(directory)}",
                        "exec " + remote_command, ""))
    stage = " ".join(shell_escape(x) for x in ("/bin/sh", "-c",
        'umask 077 && mkdir -- "$1" && cat > "$1/exec.sh" && chmod 700 "$1/exec.sh"',
        "openclaw-sandbox-exec-stage", directory))
    run = " ".join(shell_escape(x) for x in ("/bin/sh", directory + "/exec.sh"))
    cleanup = " ".join(shell_escape(x) for x in ("/bin/sh", "-c", 'rm -rf -- "$1"',
        "openclaw-sandbox-exec-cleanup", directory))
    return script, stage, run, cleanup


def main() -> int:
    if os.environ.get("CLAWGAUGE_RUN_REMOTE_PROOF") != "1":
        print("set CLAWGAUGE_RUN_REMOTE_PROOF=1 for disposable remote proof", file=sys.stderr)
        return 64
    helper_data = (HERE / "clawgauge_containment_remote.py").read_bytes()
    stage = must(ssh('d=$(mktemp -d /work/crabbox/cg-autobind-proof-XXXXXXXX); chmod 700 "$d"; cat > "$d/helper.py"; chmod 700 "$d/helper.py"; printf "%s" "$d"', helper_data), "stage helper").decode()
    if not stage.startswith("/work/crabbox/cg-autobind-proof-"):
        raise AssertionError("unexpected disposable proof path")
    helper = stage + "/helper.py"
    parent = stage + "/cells"
    root1 = FIXTURE["root"]
    root2 = "/work/crabbox/openclaw-sandboxes/openclaw-ssh-agent-clawgauge-isolation-abcdef12"
    roots = [root1, root2]
    result = {"schema": "clawgauge.openclaw-autobind-proof.v1", "disposable_remote_root": stage,
              "helper_sha256": sha(helper_data), "backend_sha256": sha(Path("~/.npm-global/lib/node_modules/openclaw/dist/ssh-backend-CErX-1SG.mjs").read_bytes()),
              "checks": {}, "receipts": {}, "resource_enforcement": {}}
    cleanup_error = None
    with tempfile.TemporaryDirectory(prefix="cg-autobind-local-") as tmp:
        local = Path(tmp)
        shim = (HERE / "clawgauge_ssh_contained.py").read_text()
        shim = shim.replace("/work/crabbox/clawgauge-controller/clawgauge_containment_remote.py", helper)
        shim = shim.replace("/work/crabbox/clawgauge-containment-cells", parent)
        (local / "clawgauge_ssh_contained.py").write_text(shim)
        wrapper = (HERE / "clawgauge_ssh_autobind.py").read_text()
        wrapper = wrapper.replace('~/.openclaw/state/clawgauge-openclaw-ssh', str(local / "maps"))
        wrapper_path = local / "clawgauge_ssh_autobind.py"
        wrapper_path.write_text(wrapper)
        config_dir = local / "openclaw-sandbox-ssh-disposable"
        config_dir.mkdir(mode=0o700)
        config = config_dir / "config"
        config.write_text("Host openclaw-sandbox\n  HostName 192.168.64.2\n  Port 22\n  BatchMode yes\n"
                          "  ConnectTimeout 5\n  ServerAliveInterval 15\n  ServerAliveCountMax 3\n"
                          "  StrictHostKeyChecking yes\n  UpdateHostKeys no\n  User crabbox\n"
                          "  UserKnownHostsFile ~/projects/clawosseum/artifacts/containment/clawosseum-ssh.known_hosts\n"
                          '  IdentityFile "~/Library/Application Support/crabbox/testboxes/cbx_981609ec9069/id_ed25519"\n'
                          "  IdentitiesOnly yes\n")
        config.chmod(0o600)
        def call(command: str, data: bytes = b"", tty: bool = False, expect: int = 0) -> bytes:
            args = [sys.executable, str(wrapper_path), "-F", str(config), "-tt" if tty else "-T",
                    "-o", "RequestTTY=force" if tty else "RequestTTY=no", "openclaw-sandbox", command]
            run = subprocess.run(args, input=data, capture_output=True, timeout=110)
            return must(run, "adapter " + shlex.split(command)[0], expect)
        def shape(key: str, root: str) -> str:
            return FIXTURE[key].replace(root1, root)
        try:
            result["checks"]["initial_check_false"] = call(FIXTURE["check"]) == b"0\n"
            if not result["checks"]["initial_check_false"]:
                raise AssertionError("pre-bootstrap check was not false")
            for index, root in enumerate(roots):
                if index == 1:
                    first = shape("stageCommand", root)
                    second = first.replace("11111111-2222-4333-8444-555555555555",
                                           "22222222-3333-4444-8555-666666666666")
                    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                        list(pool.map(call, (first, second)))
                    second_cleanup = shape("stageCleanup", root).replace(
                        "11111111-2222-4333-8444-555555555555",
                        "22222222-3333-4444-8555-666666666666")
                    call(second_cleanup)
                    active = must(ssh(shlex.join(["/usr/bin/python3", "-I", "-c",
                        "import os,sys; p=sys.argv[1]; print(len([x for x in os.listdir(p) if len(x)==32 and all(c in '0123456789abcdef' for c in x)]))",
                        parent])), "count concurrent cells").strip()
                    result["checks"]["concurrent_first_one_cell_per_root"] = active == b"2"
                else:
                    call(shape("stageCommand", root))
                result["checks"][f"cell_{index}_prepublish_check_false"] = call(shape("check", root)) == b"0\n"
                seed_dir = local / f"seed-{index}"
                seed_dir.mkdir()
                (seed_dir / ("seed.txt" if index == 0 else "other.txt")).write_text(f"cell-{index}\n")
                tar = must(subprocess.run(["/usr/bin/tar", "-C", str(seed_dir), "-cf", "-", "."], capture_output=True), "local tar")
                call(shape("upload", root), tar)
                call(shape("publish", root))
                result["checks"][f"cell_{index}_check_true"] = call(shape("check", root)) == b"1\n"
            result["checks"]["file_bridge_seed_exists"] = call(FIXTURE["file"]) == b"1\n"
            script, stage_cmd, run_cmd, cleanup_cmd = exec_shape(root1,
                "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
                f"test ! -e {shell_escape(root2 + '/workspace/other.txt')} && test ! -e ~/.openclaw/openclaw.json && test ! -e {shell_escape(helper)} && printf isolated")
            call(stage_cmd, script.encode())
            result["checks"]["exec_cell_isolation"] = call(run_cmd) == b"isolated"
            call(cleanup_cmd)
            script, stage_cmd, run_cmd, cleanup_cmd = exec_shape(root1,
                "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
                "read line; printf 'continued:%s' \"$line\"")
            call(stage_cmd, script.encode())
            result["checks"]["process_stdin_continuation"] = call(run_cmd, b"pipe-ok\n") == b"continued:pipe-ok"
            call(cleanup_cmd)
            script, stage_cmd, run_cmd, cleanup_cmd = exec_shape(root1,
                "cccccccc-dddd-4eee-8fff-000000000000", "test -t 0 && printf tty-ok")
            call(stage_cmd, script.encode())
            result["checks"]["tty_preserved"] = b"tty-ok" in call(run_cmd, tty=True)
            call(cleanup_cmd)
            script, stage_cmd, run_cmd, cleanup_cmd = exec_shape(root1,
                "dddddddd-eeee-4fff-8000-111111111111", "exit 37")
            call(stage_cmd, script.encode())
            result["checks"]["exit_code_preserved"] = call(run_cmd, expect=37) == b""
            call(cleanup_cmd)
            script, stage_cmd, run_cmd, cleanup_cmd = exec_shape(root1,
                "eeeeeeee-ffff-4000-8111-222222222222", "kill -TERM $$")
            call(stage_cmd, script.encode())
            result["checks"]["signal_exit_preserved"] = call(run_cmd, expect=143) == b""
            call(cleanup_cmd)
            result["checks"]["exec_map_removed"] = not list((local / "maps").glob("*.json"))
            result["checks"]["separate_cell_ids"] = remote(helper, "openclaw-status", parent, root1)["cell"] != remote(helper, "openclaw-status", parent, root2)["cell"]
            # Exact OpenClaw remove is the lifecycle authority and must be idempotent.
            call(shape("remove", root1))
            call(shape("remove", root1))
            result["checks"]["remove_idempotent"] = call(shape("check", root1)) == b"0\n"
            # A future scheduled janitor can retire an abandoned cell under TTL.
            cell2 = remote(helper, "openclaw-status", parent, root2)["cell"]
            marker = parent + "/openclaw-bindings/" + cell2 + ".json"
            must(ssh(shlex.join(["/usr/bin/touch", "-d", "2 days ago", marker])), "age disposable marker")
            swept = remote(helper, "openclaw-sweep", parent)
            result["checks"]["stale_sweep"] = swept["expired"] == [cell2]
            call(shape("remove", root2))
            for root in roots:
                cell = remote(helper, "openclaw-status", parent, root)["cell"]
                audit = json.loads(must(ssh(shlex.join(["/usr/bin/python3", "-I", helper, "audit", "--parent", parent, "--cell", cell])), "audit"))
                result["receipts"][cell] = audit
                inspected = json.loads(must(ssh(shlex.join(["/usr/bin/python3", "-I", "-c",
                    "import json,sys; r=json.load(open(sys.argv[1])); c=next(e for e in r['events'] if e['event']=='create'); d=next(e for e in r['events'] if e['event']=='destroy_complete'); print(json.dumps({'resource_enforcement':c['details']['resource_enforcement'],'members_after':d['details']['members_after']}))",
                    parent + "/receipts/" + cell + ".json"])), "inspect immutable receipt"))
                result["resource_enforcement"][cell] = inspected["resource_enforcement"]
                result["checks"]["namespace_empty_" + cell[:8]] = inspected["members_after"] == []
                result["checks"]["retired_" + cell[:8]] = remote(helper, "openclaw-status", parent, root)["status"] == "retired"
            result["checks"]["honest_rlimit_floor"] = all(
                row["strategy"] == "per-process-rlimit-plus-controller-wall-timeout"
                and row["aggregate_cell_cpu_quota"] is False
                and row["aggregate_cell_memory_quota"] is False
                and row["aggregate_cell_process_quota"] is False
                and row["process_count_semantics"] == "RLIMIT_NPROC is shared real-UID accounting"
                for row in result["resource_enforcement"].values())
            result["checks"]["no_active_cell_roots"] = must(ssh(shlex.join(["/usr/bin/python3", "-I", "-c", "import os,sys; p=sys.argv[1]; print(len([x for x in os.listdir(p) if len(x)==32 and all(c in '0123456789abcdef' for c in x)]))", parent])), "list cells").strip() == b"0"
            if not all(result["checks"].values()):
                raise AssertionError("autobind integration check failed: " + str(result["checks"]))
        finally:
            for root in roots:
                try:
                    remote(helper, "openclaw-destroy", parent, root)
                except Exception as exc:
                    cleanup_error = str(exc)
            if cleanup_error is None:
                cleanup = ssh(shlex.join(["/usr/bin/python3", "-I", "-c",
                    "import pathlib,shutil,sys; p=pathlib.Path(sys.argv[1]); assert p.name.startswith('cg-autobind-proof-') and str(p.parent)=='/work/crabbox'; shutil.rmtree(p)", stage]))
                if cleanup.returncode:
                    cleanup_error = cleanup.stderr.decode(errors="replace")[-500:]
    result["checks"]["disposable_root_removed"] = ssh(shlex.join(["/usr/bin/test", "!", "-e", stage])).returncode == 0
    result["checks"]["local_staging_removed"] = not Path(tmp).exists()
    if cleanup_error:
        result["cleanup_error"] = cleanup_error
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if cleanup_error or not all(result["checks"].values()):
        raise AssertionError("disposable proof incomplete: " + str(result["checks"]) + "; cleanup=" + str(cleanup_error))
    print(json.dumps({"proof": str(OUT), "checks": result["checks"], "receipt_count": len(result["receipts"])}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
