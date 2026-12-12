#!/usr/bin/env python3
"""Opt-in provider-free regression for PID-namespace escape teardown.

The helper is streamed into one uniquely named disposable Apple Container root.
Nothing is installed, no live SSH profile or sandbox is changed, and every cell
and proof root must be gone before the test passes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shlex
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPER = HERE / "clawgauge_containment_remote.py"
SSH = ["/usr/bin/ssh", "-F", "/dev/null", "-T", "-p", "22", "-i",
       "~/Library/Application Support/crabbox/testboxes/cbx_981609ec9069/id_ed25519",
       "-o", "IdentitiesOnly=yes",
       "-o", "UserKnownHostsFile=~/projects/clawosseum/artifacts/containment/clawosseum-ssh.known_hosts",
       "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
       "crabbox@192.168.64.2"]


def ssh(command: str, *, data: bytes | None = None, timeout: int = 80) -> subprocess.CompletedProcess:
    return subprocess.run([*SSH, command], input=data, capture_output=True, timeout=timeout)


def invoke(argv: list[str], *, timeout: int = 80, expect: int = 0) -> str:
    result = ssh(shlex.join(argv), timeout=timeout)
    if result.returncode != expect:
        raise AssertionError(
            f"remote rc {result.returncode}, expected {expect}: {result.stderr.decode()[-1200:]}")
    return result.stdout.decode()


def encoded(command: str | list[str]) -> str:
    payload = json.dumps(command).encode() if isinstance(command, list) else command.encode()
    return base64.b64encode(payload).decode()


def marker_processes(marker: str) -> list[dict]:
    code = r'''import json,os,pathlib,sys
needle=sys.argv[1].encode()
excluded=set()
pid=os.getpid()
while pid>1 and pid not in excluded:
 excluded.add(pid)
 try:
  raw=pathlib.Path(f"/proc/{pid}/stat").read_text(); pid=int(raw[raw.rfind(")")+2:].split()[1])
 except Exception: break
rows=[]
for entry in pathlib.Path("/proc").iterdir():
 if not entry.name.isdigit() or int(entry.name) in excluded: continue
 try:
  cmd=(entry/"cmdline").read_bytes()
  if needle in cmd: rows.append({"pid":int(entry.name),"cmd_sha256":__import__("hashlib").sha256(cmd).hexdigest()})
 except (FileNotFoundError,PermissionError,ProcessLookupError): pass
print(json.dumps(rows,sort_keys=True))'''
    return json.loads(invoke(["python3", "-I", "-c", code, marker]))


def identity_alive(pid: int, start_time: str) -> bool:
    code = r'''import pathlib,sys
p=pathlib.Path(f"/proc/{sys.argv[1]}/stat")
try:
 raw=p.read_text(); observed=raw[raw.rfind(")")+2:].split()[19]
 print("true" if observed==sys.argv[2] else "false")
except (FileNotFoundError,PermissionError,ProcessLookupError): print("false")'''
    return invoke(["python3", "-I", "-c", code, str(pid), start_time]).strip() == "true"


@unittest.skipUnless(os.getenv("CLAWGAUGE_RUN_ESCAPE_PROOF") == "1",
                     "opt-in disposable escape regression")
class AppleContainerEscapeProof(unittest.TestCase):
    def test_escape_timeout_signal_replay_and_cleanup(self) -> None:
        stage = ssh(
            'd=$(mktemp -d /work/crabbox/cg-escape-repair-XXXXXXXX); '
            'chmod 700 "$d"; cat > "$d/helper.py"; chmod 700 "$d/helper.py"; printf "%s" "$d"',
            data=HELPER.read_bytes(), timeout=20)
        self.assertEqual(stage.returncode, 0, stage.stderr.decode())
        root = Path(stage.stdout.decode())
        self.assertEqual(root.parent, Path("/work/crabbox"))
        self.assertTrue(root.name.startswith("cg-escape-repair-"))
        helper = str(root / "helper.py")
        parent = str(root / "cells")
        cells: list[str] = []
        completed: set[str] = set()
        proof = {"schema": "clawgauge.containment-escape-regression.v1",
                 "helper_sha256": hashlib.sha256(HELPER.read_bytes()).hexdigest(),
                 "root": str(root)}

        def create(cell: str, *extra: str) -> dict:
            result = json.loads(invoke(
                ["python3", helper, "create", "--parent", parent, "--cell", cell, *extra],
                timeout=30))
            cells.append(cell)
            return result

        def destroy(cell: str) -> dict:
            result = json.loads(invoke(
                ["python3", helper, "destroy", "--parent", parent, "--cell", cell],
                timeout=30))
            completed.add(cell)
            return result

        try:
            preflight = json.loads(invoke(["python3", helper, "preflight"]))
            self.assertEqual(preflight["cleanup_strategy"],
                             "kill PID-namespace init and require empty namespace")
            self.assertFalse(preflight["aggregate_cell_quotas_enforced"])
            proof["preflight"] = preflight

            # Parent and cell inputs must be canonical before anything is made.
            traversal_cell = secrets.token_hex(16)
            traversal = ssh(shlex.join(
                ["python3", helper, "create", "--parent", parent + "/../escape",
                 "--cell", traversal_cell]), timeout=20)
            self.assertEqual(traversal.returncode, 74)
            invalid_cell = ssh(shlex.join(
                ["python3", helper, "create", "--parent", parent,
                 "--cell", "../escape"]), timeout=20)
            self.assertNotEqual(invalid_cell.returncode, 0)
            proof["path_traversal_blocked"] = True

            # Fail after namespace startup during seed copy, then prove neither
            # the cell root nor a process carrying that exact cell path remains.
            bad_seed = root / "bad-seed"
            make_bad = invoke(["python3", "-I", "-c",
                               "import pathlib,sys;p=pathlib.Path(sys.argv[1]);p.mkdir(mode=0o700);[(p/f'{i:03}.txt').write_text('x') for i in range(129)]",
                               str(bad_seed)])
            self.assertEqual(make_bad, "")
            bad_cell = secrets.token_hex(16)
            bad_base = str(root / "cells" / bad_cell)
            failed = ssh(shlex.join(
                ["python3", helper, "create", "--parent", parent,
                 "--cell", bad_cell, "--seed", str(bad_seed)]), timeout=30)
            self.assertEqual(failed.returncode, 74, failed.stderr.decode())
            self.assertEqual(invoke(["test", "!", "-e", bad_base]), "")
            self.assertEqual(marker_processes(bad_base), [])
            proof["failed_setup_clean"] = True

            # The create receipt states only the limits actually observed in a
            # process, and explicitly disclaims aggregate CPU/memory/PID quotas.
            cell = secrets.token_hex(16)
            created = create(cell)
            enforcement = created["resource_enforcement"]
            expected = {"cpu_seconds": 15, "address_bytes": 1024 * 1024 * 1024,
                        "file_bytes": 32 * 1024 * 1024, "open_files": 128,
                        "processes": 128, "core_bytes": 0}
            for name, limit in expected.items():
                self.assertEqual(enforcement["observed_rlimits"][name],
                                 {"soft": limit, "hard": limit})
            self.assertFalse(enforcement["aggregate_cell_cpu_quota"])
            self.assertFalse(enforcement["aggregate_cell_memory_quota"])
            self.assertFalse(enforcement["aggregate_cell_process_quota"])
            resource_probe = '''import json,resource
print(json.dumps({"cpu_seconds":resource.getrlimit(resource.RLIMIT_CPU),"address_bytes":resource.getrlimit(resource.RLIMIT_AS),"file_bytes":resource.getrlimit(resource.RLIMIT_FSIZE),"open_files":resource.getrlimit(resource.RLIMIT_NOFILE),"processes":resource.getrlimit(resource.RLIMIT_NPROC),"core_bytes":resource.getrlimit(resource.RLIMIT_CORE)}))'''
            observed = json.loads(invoke(
                ["python3", helper, "exec", "--parent", parent, "--cell", cell,
                 "--command-b64", encoded("python3 -c " + shlex.quote(resource_probe))]))
            for name, limit in expected.items():
                self.assertEqual(observed[name], [limit, limit])
            proof["resource_enforcement"] = enforcement

            marker = secrets.token_hex(8)
            record_name = f"escape-{marker}.json"
            escape_code = f'''import json,os,resource,time
record="/workspace/{record_name}"
first=os.fork()
if first:
 os.waitpid(first,0); os._exit(0)
os.setsid()
second=os.fork()
if second: os._exit(0)
time.sleep(.1)
limit=resource.getrlimit(resource.RLIMIT_NOFILE)[0]
if limit<0 or limit>4096: limit=4096
os.closerange(0,int(limit))
payload={{"marker":"{marker}","pid":os.getpid(),"ppid":os.getppid(),"sid":os.getsid(0),"pgid":os.getpgrp(),"inherited_fds_closed":True}}
fd=os.open(record,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
os.write(fd,json.dumps(payload,sort_keys=True).encode()); os.fsync(fd); os.close(fd)
while True: time.sleep(60)'''
            invoke(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                    "--command-b64", encoded("python3 -c " + shlex.quote(escape_code))])
            identity = json.loads(invoke(
                ["python3", helper, "exec", "--parent", parent, "--cell", cell,
                 "--command-b64", encoded(f"cat {shlex.quote(record_name)}")]))
            self.assertEqual(identity["marker"], marker)
            self.assertTrue(identity["inherited_fds_closed"])
            self.assertNotEqual(identity["pid"], identity["sid"])
            self.assertEqual(identity["sid"], identity["pgid"])

            bad_export = ssh(shlex.join(
                ["python3", helper, "export", "--parent", parent, "--cell", cell,
                 "--entries-b64", encoded(["../escape"])]), timeout=20)
            self.assertEqual(bad_export.returncode, 74)

            cleanup = destroy(cell)
            lifecycle = cleanup["namespace_teardown"]
            matches = [row for row in lifecycle["members_before"]
                       if row["namespace_pid"] == identity["pid"]]
            self.assertEqual(len(matches), 1, lifecycle)
            escaped_outer = matches[0]
            self.assertEqual(lifecycle["method"], "pid-namespace-init-sigkill")
            self.assertTrue(lifecycle["keeper_signaled"])
            self.assertEqual(lifecycle["members_after"], [])
            self.assertFalse(identity_alive(escaped_outer["outer_pid"], escaped_outer["start_time"]))
            main_receipt = json.loads(invoke(["cat", cleanup["receipt"]]))
            create_events = [row for row in main_receipt["events"] if row["event"] == "create"]
            self.assertEqual(len(create_events), 1)
            self.assertEqual(create_events[0]["details"]["resource_enforcement"], enforcement)
            audit = json.loads(invoke(
                ["python3", helper, "audit", "--parent", parent, "--cell", cell]))
            self.assertTrue(audit["valid"])

            again = destroy(cell)
            self.assertTrue(again["idempotent"])
            self.assertEqual(again["receipt_sha256"], cleanup["receipt_sha256"])
            stale = ssh(shlex.join(
                ["python3", helper, "exec", "--parent", parent, "--cell", cell,
                 "--command-b64", encoded("true")]), timeout=20)
            self.assertEqual(stale.returncode, 74)
            replay = ssh(shlex.join(
                ["python3", helper, "create", "--parent", parent, "--cell", cell]),
                timeout=20)
            self.assertEqual(replay.returncode, 74)
            proof["escape"] = {"candidate_identity": identity,
                               "outer_identity": escaped_outer,
                               "teardown_method": lifecycle["method"],
                               "keeper_signaled": lifecycle["keeper_signaled"],
                               "receipt_sha256": cleanup["receipt_sha256"],
                               "idempotent_destroy": True, "stale_replay_blocked": True}

            # A controller wall timeout must tear down the entire PID namespace
            # and bind that fact into the HMAC-protected exec event.
            timeout_cell = secrets.token_hex(16)
            create(timeout_cell)
            timed = ssh(shlex.join(
                ["python3", helper, "exec", "--parent", parent, "--cell", timeout_cell,
                 "--command-b64", encoded("sleep 60")]), timeout=70)
            self.assertEqual(timed.returncode, 124, timed.stderr.decode())
            timed_cleanup = destroy(timeout_cell)
            timed_receipt = json.loads(invoke(["cat", timed_cleanup["receipt"]]))
            timed_events = [row for row in timed_receipt["events"]
                            if row["event"] == "exec" and row["details"]["timed_out"]]
            self.assertEqual(len(timed_events), 1)
            self.assertEqual(timed_events[0]["details"]["exit_code"], 124)
            self.assertEqual(timed_events[0]["details"]["namespace_teardown"]["members_after"], [])
            proof["timeout_receipt_sha256"] = timed_cleanup["receipt_sha256"]

            # SIGTERM to the transport helper follows the same namespace-init
            # teardown path; process-group cleanup is only for the local nsenter.
            signal_cell = secrets.token_hex(16)
            create(signal_cell)
            out_path, err_path = root / "signal.out", root / "signal.err"
            exec_argv = ["python3", helper, "exec", "--parent", parent,
                         "--cell", signal_cell, "--command-b64", encoded("sleep 60")]
            shell = (f"set +e; {shlex.join(exec_argv)} >{shlex.quote(str(out_path))} "
                     f"2>{shlex.quote(str(err_path))} & p=$!; sleep 1; kill -TERM \"$p\"; "
                     'wait "$p"; rc=$?; printf "%s" "$rc"')
            signaled = ssh("/bin/sh -c " + shlex.quote(shell), timeout=30)
            self.assertEqual(signaled.returncode, 0, signaled.stderr.decode())
            self.assertEqual(signaled.stdout.decode(), "74")
            signal_cleanup = destroy(signal_cell)
            signal_receipt = json.loads(invoke(["cat", signal_cleanup["receipt"]]))
            signal_events = [row for row in signal_receipt["events"]
                             if row["event"] == "exec"
                             and row["details"].get("transport_signal") == 15]
            self.assertEqual(len(signal_events), 1)
            self.assertEqual(signal_events[0]["details"]["namespace_teardown"]["members_after"], [])
            proof["signal_receipt_sha256"] = signal_cleanup["receipt_sha256"]
            proof["passed"] = True
            print(json.dumps(proof, indent=2, sort_keys=True))
        finally:
            for cell in cells:
                if cell in completed:
                    continue
                try:
                    destroy(cell)
                except Exception:
                    pass
            residual = marker_processes(str(root))
            if residual:
                self.fail(f"residual proof processes: {residual}")
            cleanup_code = r'''import pathlib,shutil,sys
p=pathlib.Path(sys.argv[1])
assert p.parent==pathlib.Path("/work/crabbox") and p.name.startswith("cg-escape-repair-")
shutil.rmtree(p)
assert not p.exists()'''
            removed = ssh(shlex.join(["python3", "-I", "-c", cleanup_code, str(root)]),
                          timeout=30)
            self.assertEqual(removed.returncode, 0, removed.stderr.decode())


if __name__ == "__main__":
    unittest.main()
