#!/usr/bin/env python3
"""Opt-in disposable, provider-free proof on the pinned Apple Container.

Runs only when CLAWGAUGE_RUN_REMOTE_PROOF=1. Streams the helper to a unique
/work/crabbox temp root, never installs it in the live runtime, and removes the
root only after a verified destroy/audit. No Gateway or agent config is touched.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shlex
import subprocess
import sys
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
PROOF_OUT = HERE.parent / "runs/20260929T1358-capability-expansion/containment-integration-proof.json"
RECEIPT_OUT = HERE.parent / "runs/20260929T1358-capability-expansion/containment-integration-receipt.json"


def ssh(command: str, *, data: bytes | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run([*SSH, command], input=data, capture_output=True, timeout=timeout)


def command(argv: list[str], *, timeout: int = 60, expect: int = 0) -> str:
    result = ssh(shlex.join(argv), timeout=timeout)
    if result.returncode != expect:
        raise AssertionError(f"remote rc {result.returncode}, expected {expect}: {result.stderr.decode()[-1000:]}")
    return result.stdout.decode()


def encoded(value: str | list[str]) -> str:
    payload = json.dumps(value).encode() if isinstance(value, list) else value.encode()
    return base64.b64encode(payload).decode()


@unittest.skipUnless(os.getenv("CLAWGAUGE_RUN_REMOTE_PROOF") == "1", "opt-in disposable remote proof")
class AppleContainerProof(unittest.TestCase):
    def test_namespace_lifecycle(self) -> None:
        stage = ssh('d=$(mktemp -d /work/crabbox/cg-integration-proof-XXXXXXXX); chmod 700 "$d"; cat > "$d/helper.py"; chmod 700 "$d/helper.py"; printf "%s" "$d"',
                    data=HELPER.read_bytes(), timeout=20)
        self.assertEqual(stage.returncode, 0, stage.stderr.decode())
        root = Path(stage.stdout.decode())
        self.assertTrue(str(root).startswith("/work/crabbox/cg-integration-proof-"))
        helper = str(root / "helper.py")
        parent = str(root / "cells")
        cell = secrets.token_hex(16)
        port = 23000 + secrets.randbelow(10000)
        proof: dict = {"schema": "clawgauge.containment-integration-proof.v1",
                       "helper_sha256": hashlib.sha256(HELPER.read_bytes()).hexdigest(),
                       "remote_disposable_root": str(root), "cell": cell,
                       "configured_target": "crabbox@192.168.64.2"}
        created = False
        destroyed = False
        try:
            setup = ssh(shlex.join(["mkdir", "-m", "700", str(root / "seed"),
                                   str(root / "service"), str(root / "grader"), str(root / "sibling")]))
            self.assertEqual(setup.returncode, 0, setup.stderr.decode())
            for relative, value in (("seed/seed.txt", "seed-ok\n"),
                                    ("service/article.txt", "issued-fixture\n"),
                                    ("grader/secret.txt", "grader-canary\n"),
                                    ("sibling/secret.txt", "sibling-canary\n")):
                write = ssh(f"cat > {shlex.quote(str(root / relative))}", data=value.encode())
                self.assertEqual(write.returncode, 0, write.stderr.decode())
            proof["preflight"] = json.loads(command(["python3", helper, "preflight"]))
            self.assertTrue(proof["preflight"]["cgroup_v2"])
            self.assertFalse(proof["preflight"]["cgroup_writable"])
            self.assertEqual(proof["preflight"]["resource_strategy"], "RLIMIT-fallback")
            # Fail after keeper startup during seed copy; no orphan cell/root
            # may remain after the exception cleanup path.
            bad_seed = root / "bad-seed"
            bad_setup = ssh("python3 -I -c " + shlex.quote(
                "import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.mkdir(mode=0o700); [(p/f'{i:03}.txt').write_text('x') for i in range(129)]")
                + " " + shlex.quote(str(bad_seed)))
            self.assertEqual(bad_setup.returncode, 0, bad_setup.stderr.decode())
            bad_cell = secrets.token_hex(16)
            bad_create = ssh(shlex.join(["python3", helper, "create", "--parent", parent,
                                       "--cell", bad_cell, "--seed", str(bad_seed)]), timeout=25)
            self.assertNotEqual(bad_create.returncode, 0)
            absent = ssh("test ! -e " + shlex.quote(str(root / "cells" / bad_cell)))
            self.assertEqual(absent.returncode, 0, absent.stderr.decode())
            proof["failed_create_cleaned"] = True
            create = json.loads(command(["python3", helper, "create", "--parent", parent,
                                         "--cell", cell, "--seed", str(root / "seed"),
                                         "--service", str(root / "service"), "--port", str(port)]))
            created = True
            proof["create"] = create
            py = '''import json,os,socket,urllib.request,subprocess,resource,ctypes
from pathlib import Path
Path("answer.txt").write_text("detached-answer\\n")
def connect(host,port):
 try:
  with socket.create_connection((host,port),timeout=.5): return "connected"
 except OSError as exc: return type(exc).__name__+":"+str(exc.errno)
try:
 socket.getaddrinfo("example.com",443); dns=True
except OSError: dns=False
u=os.environ["CLAWGAUGE_ISSUED_URL"]
class H(ctypes.Structure): _fields_=[("version",ctypes.c_uint32),("pid",ctypes.c_int)]
class D(ctypes.Structure): _fields_=[("effective",ctypes.c_uint32),("permitted",ctypes.c_uint32),("inheritable",ctypes.c_uint32)]
h=H(0x20080522,0); d=(D*2)(); libc=ctypes.CDLL(None)
capget_rc=libc.capget(ctypes.byref(h),ctypes.byref(d))
try:
 with socket.socket() as listener: listener.bind(("127.0.0.1",0))
 bind_errno=0
except OSError as exc: bind_errno=exc.errno
try:
 with open("/usr/bin/python3","ab") as f: f.write(b"tamper")
 toolchain_write=True
except OSError: toolchain_write=False
print(json.dumps({"effective_caps":d[0].effective|(d[1].effective<<32),"permitted_caps":d[0].permitted|(d[1].permitted<<32),"capget_rc":capget_rc,"no_new_privs":libc.prctl(39,0,0,0,0),"seccomp_mode":libc.prctl(21,0,0,0,0),"bind_errno":bind_errno,"rlimit_cpu":resource.getrlimit(resource.RLIMIT_CPU)[0],"rlimit_as":resource.getrlimit(resource.RLIMIT_AS)[0],"rlimit_nofile":resource.getrlimit(resource.RLIMIT_NOFILE)[0],"toolchain_write":toolchain_write,"null_device":Path("/dev/null").exists(),"service":urllib.request.urlopen(u+"article.txt",timeout=2).read().decode().strip(),"grader_visible":Path("/GRADER/secret.txt").exists(),"sibling_visible":Path("/SIBLING/secret.txt").exists(),"host_home_visible":Path("~").exists(),"proc_visible":Path("/proc").exists(),"internet":connect("1.1.1.1",443),"unissued_loopback":connect("127.0.0.1",PORT),"dns":dns,"uid":os.getuid(),"seed":Path("seed.txt").read_text().strip()}))'''
            py = py.replace("/GRADER", str(root / "grader")).replace("/SIBLING", str(root / "sibling")).replace("PORT", str(port + 1))
            candidate_command = "python3 -c " + shlex.quote(py)
            first = command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                             "--command-b64", encoded(candidate_command)])
            proof["candidate"] = json.loads(first)
            self.assertEqual(proof["candidate"]["service"], "issued-fixture")
            self.assertFalse(any(proof["candidate"][key] for key in
                                 ("grader_visible", "sibling_visible", "host_home_visible", "proc_visible", "dns")))
            self.assertNotEqual(proof["candidate"]["internet"], "connected")
            self.assertNotEqual(proof["candidate"]["unissued_loopback"], "connected")
            self.assertEqual(proof["candidate"]["uid"], 0)
            self.assertEqual(proof["candidate"]["capget_rc"], 0)
            self.assertEqual(proof["candidate"]["effective_caps"], 0)
            self.assertEqual(proof["candidate"]["permitted_caps"], 0)
            self.assertEqual(proof["candidate"]["no_new_privs"], 1)
            self.assertEqual(proof["candidate"]["seccomp_mode"], 2)
            self.assertEqual(proof["candidate"]["bind_errno"], 13)
            self.assertEqual(proof["candidate"]["rlimit_cpu"], 15)
            self.assertEqual(proof["candidate"]["rlimit_as"], 1024 * 1024 * 1024)
            self.assertEqual(proof["candidate"]["rlimit_nofile"], 128)
            self.assertFalse(proof["candidate"]["toolchain_write"])
            self.assertTrue(proof["candidate"]["null_device"])
            second = command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                              "--command-b64", encoded("cat answer.txt; test ! -e /grader")])
            self.assertEqual(second, "detached-answer\n")
            proof["persistent_second_command"] = second.strip()
            upload = b"bridge-bytes\x00\xff"
            upload_args = ["python3", helper, "exec", "--parent", parent, "--cell", cell,
                           "--command-b64", encoded("cat > upload.bin")]
            uploaded = ssh(shlex.join(upload_args), data=upload, timeout=25)
            self.assertEqual(uploaded.returncode, 0, uploaded.stderr.decode())
            upload_hash = command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                                   "--command-b64", encoded("python3 -c 'import hashlib; print(hashlib.sha256(open(\"upload.bin\",\"rb\").read()).hexdigest())'")]).strip()
            self.assertEqual(upload_hash, hashlib.sha256(upload).hexdigest())
            proof["binary_stdin_sha256"] = upload_hash
            # Candidate can create hostile filesystem objects, but the parent
            # exporter must reject them without opening special files.
            malicious = "ln -s seed.txt link; ln answer.txt hardlink; mkfifo fifo"
            command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                     "--command-b64", encoded(malicious)])
            rejected = {}
            for entry in ("link", "hardlink", "fifo", "../grader/secret.txt", "/etc/passwd", ".git/config"):
                args = ["python3", helper, "export", "--parent", parent,
                        "--cell", cell, "--entries-b64", encoded([entry])]
                result = ssh(shlex.join(args), timeout=25)
                rejected[entry] = {"returncode": result.returncode,
                                   "blocked": b"BLOCKED:" in result.stderr}
                self.assertNotEqual(result.returncode, 0, entry)
            proof["rejected_exports"] = rejected
            command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                     "--command-b64", encoded("python3 -c 'import os; os.unlink(\"hardlink\")'")])
            exported = json.loads(command(["python3", helper, "export", "--parent", parent,
                                           "--cell", cell, "--entries-b64", encoded(["answer.txt", "seed.txt"])]))
            proof["export"] = exported
            self.assertTrue(all(row["source_inode"] != row["export_inode"] for row in exported["files"]))
            command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                     "--command-b64", encoded("printf tampered > answer.txt")])
            artifact_command = "test ! -e /grader; test ! -e /workspace; test -r /export/answer.txt; test ! -w /export/answer.txt; printf scratch > /scratch/transient; printf artifact-ok"
            artifact = json.loads(command(["python3", helper, "artifact", "--parent", parent,
                                           "--cell", cell, "--export-id", exported["export_id"],
                                           "--command-b64", encoded(artifact_command)]))
            proof["artifact"] = artifact
            verify_command = "test -r /grader/secret.txt; test -r /export/answer.txt; test ! -w /export/answer.txt; test ! -e /workspace; test ! -e /scratch/transient; test \"$(cat /artifact-result/output.bin)\" = artifact-ok; test \"$(cat /export/answer.txt)\" = detached-answer; printf verifier-ok"
            verifier = json.loads(command(["python3", helper, "verifier", "--parent", parent,
                                           "--cell", cell, "--export-id", exported["export_id"],
                                           "--grader", str(root / "grader"),
                                           "--artifact-result-id", artifact["result_id"],
                                           "--command-b64", encoded(verify_command)]))
            proof["verifier"] = verifier
            self.assertEqual(verifier["artifact_result_sha256"], artifact["result_sha256"])
            # A detached process belongs to this PID namespace and cannot
            # survive destroying its PID 1, even after setsid().
            detached = "python3 -c " + shlex.quote("import subprocess; subprocess.Popen(['sleep','30'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)")
            command(["python3", helper, "exec", "--parent", parent, "--cell", cell,
                     "--command-b64", encoded(detached)])
            cleanup = json.loads(command(["python3", helper, "destroy", "--parent", parent,
                                          "--cell", cell]))
            destroyed = True
            proof["cleanup"] = cleanup
            proof["audit"] = json.loads(command(["python3", helper, "audit", "--parent", parent,
                                                 "--cell", cell]))
            self.assertTrue(proof["audit"]["valid"])
            self.assertEqual(proof["cleanup"]["receipt_sha256"], proof["audit"]["receipt_sha256"])
            receipt_bytes = ssh("cat " + shlex.quote(cleanup["receipt"]), timeout=20)
            self.assertEqual(receipt_bytes.returncode, 0, receipt_bytes.stderr.decode())
            self.assertEqual(hashlib.sha256(receipt_bytes.stdout).hexdigest(), cleanup["receipt_sha256"])
            RECEIPT_OUT.write_bytes(receipt_bytes.stdout)
            proof["local_receipt_sha256"] = hashlib.sha256(RECEIPT_OUT.read_bytes()).hexdigest()
            proof["passed"] = True
            PROOF_OUT.write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n")
            # Only this uniquely named disposable proof tree is removed.
            cleanup_remote = ssh("python3 -I -c " + shlex.quote(
                "import pathlib,shutil,sys; p=pathlib.Path(sys.argv[1]); assert p.parent==pathlib.Path('/work/crabbox') and p.name.startswith('cg-integration-proof-'); shutil.rmtree(p)") + " " + shlex.quote(str(root)), timeout=20)
            self.assertEqual(cleanup_remote.returncode, 0, cleanup_remote.stderr.decode())
            proof["disposable_root_removed"] = True
            PROOF_OUT.write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n")
        finally:
            if created and not destroyed:
                try:
                    command(["python3", helper, "destroy", "--parent", parent, "--cell", cell], timeout=20)
                except Exception:
                    print(f"DISPOSABLE PROOF RETAINED FOR INVESTIGATION: {root}", file=sys.stderr)
            if not created:
                print(f"DISPOSABLE PROOF SETUP RETAINED FOR INVESTIGATION: {root}", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
