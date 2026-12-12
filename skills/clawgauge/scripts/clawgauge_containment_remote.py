#!/usr/bin/env python3
"""Opt-in, rootless ClawGauge cell primitive for the proven Linux Apple Container.

This file is intentionally not deployed.  The trusted controller owns create,
export, artifact, verify and destroy; the SSH transport may call only ``exec``
with a pre-issued cell.  Candidate code never receives the parent root path.
The kernel boundary is a user/mount/net/PID/IPC/UTS namespace plus chroot and
capability drop, not a VM or a defense against kernel exploits.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import errno
import fcntl
import hashlib
import hmac
import json
import os
import platform
import re
import resource
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "clawgauge.containment.v1"
CELL_RE = re.compile(r"[a-f0-9]{32}\Z")
ID_RE = re.compile(r"[a-f0-9]{16}\Z")
RESERVED = {".git", ".hg", ".svn", ".venv", "__pycache__", "node_modules"}
LIMITS = {"cpu_seconds": 15, "address_bytes": 1024 * 1024 * 1024,
          "file_bytes": 32 * 1024 * 1024, "open_files": 128, "processes": 128,
          "wall_seconds": 45, "output_bytes": 2 * 1024 * 1024,
          "export_bytes": 32 * 1024 * 1024, "export_files": 128}
RLIMITS = (("cpu_seconds", resource.RLIMIT_CPU),
           ("address_bytes", resource.RLIMIT_AS),
           ("file_bytes", resource.RLIMIT_FSIZE),
           ("open_files", resource.RLIMIT_NOFILE),
           ("processes", resource.RLIMIT_NPROC),
           ("core_bytes", resource.RLIMIT_CORE))
SCRIPT = Path(__file__).resolve()
DEFAULT_PARENT = Path("/work/crabbox/clawgauge-containment-cells")
OPENCLAW_WORKSPACE_ROOT = "/work/crabbox/openclaw-sandboxes"
OPENCLAW_RUNTIME_RE = re.compile(
    r"openclaw-ssh-(?:workspace-[a-f0-9]{32}|[a-z0-9][a-z0-9._-]{0,31}-[a-f0-9]{1,8})\Z")
OPENCLAW_CELL_TTL = 24 * 60 * 60
OPENCLAW_MAX_BINDINGS = 512
OPENCLAW_SWEEP_BATCH = 4


class Blocked(RuntimeError):
    pass


class TransportInterrupted(Blocked):
    def __init__(self, signum: int) -> None:
        super().__init__(f"SSH transport interrupted by signal {signum}")
        self.signum = signum


def canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_id(value: str, regex: re.Pattern[str] = CELL_RE) -> str:
    if not regex.fullmatch(value):
        raise Blocked("invalid cell/export id")
    return value


def safe_regular_bytes(path: Path, *, owner_only: bool = True) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_nlink != 1 or (owner_only and st.st_mode & 0o077)):
            raise Blocked(f"unsafe trusted file: {path}")
        chunks = []
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(fd)


def read_json_file(path: Path, *, owner_only: bool = True) -> dict:
    value = json.loads(safe_regular_bytes(path, owner_only=owner_only))
    if not isinstance(value, dict):
        raise Blocked(f"trusted JSON object required: {path}")
    return value


def write_new_file(path: Path, payload: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(fd, payload[offset:])
        os.fsync(fd)
    finally:
        os.close(fd)


def secure_parent(path: Path, create: bool = False) -> Path:
    # In production this is a trusted, fixed controller path. Tests may use a
    # fresh /tmp root, but never accept a symlink or world-writable parent.
    if not path.is_absolute() or path == Path("/"):
        raise Blocked("parent must be absolute")
    # Reject lexical traversal and every symlinked ancestor. The production
    # parent is fixed by the controller; tests use a fresh canonical temp root.
    if path != Path(os.path.normpath(str(path))) or path.resolve(strict=False) != path:
        raise Blocked("parent path must be canonical and symlink-free")
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.resolve(strict=True) != path:
        raise Blocked("parent path changed during setup")
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Blocked("parent ownership/mode is unsafe")
    return path


def cell_base(parent: Path, cell: str) -> Path:
    return parent / safe_id(cell)


def process_start(pid: int) -> str:
    raw = Path(f"/proc/{pid}/stat").read_text()
    return raw[raw.rfind(")") + 2:].split()[19]  # field 22, after pid/comm


def live_pid(pid: int, start: str) -> bool:
    try:
        return process_start(pid) == start
    except (FileNotFoundError, ProcessLookupError, PermissionError, ValueError, IndexError):
        return False


def namespace_members(pid_namespace: str) -> list[dict]:
    members = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if os.readlink(entry / "ns/pid") != pid_namespace:
                continue
            raw = (entry / "stat").read_text()
            tail = raw[raw.rfind(")") + 2:].split()
            nspid = None
            for line in (entry / "status").read_text().splitlines():
                if line.startswith("NSpid:"):
                    values = [int(value) for value in line.split()[1:]]
                    nspid = values[-1] if values else None
                    break
            members.append({"outer_pid": int(entry.name), "start_time": tail[19],
                            "state": tail[0], "namespace_pid": nspid})
        except (FileNotFoundError, ProcessLookupError, PermissionError, ValueError, IndexError):
            continue
    return sorted(members, key=lambda row: row["outer_pid"])


def terminate_namespace(state: dict, *, timeout: float = 8) -> dict:
    """Terminate a cell by killing PID 1, never by chasing process groups.

    Linux destroys every process in a PID namespace when its namespace init
    exits. We bind PID/start/namespace identities before signaling, then require
    the namespace to disappear completely (including zombies) before success.
    """
    try:
        keeper_pid = int(state["keeper_outer_pid"])
        keeper_start = str(state["keeper_start"])
        unshare_pid = int(state["unshare_pid"])
        unshare_start = str(state["unshare_start"])
        pid_namespace = str(state["namespaces"]["pid"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Blocked("cell lifecycle state malformed") from exc
    before = namespace_members(pid_namespace)
    keeper_signaled = False
    if live_pid(keeper_pid, keeper_start):
        try:
            if os.readlink(f"/proc/{keeper_pid}/ns/pid") != pid_namespace:
                raise Blocked("keeper no longer owns recorded PID namespace")
            os.kill(keeper_pid, signal.SIGKILL)
            keeper_signaled = True
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + timeout
    while True:
        survivors = namespace_members(pid_namespace)
        if not survivors:
            break
        if time.monotonic() >= deadline:
            raise Blocked(f"PID namespace survived init teardown: {survivors}")
        time.sleep(.05)
    wrapper_signaled = False
    wrapper_deadline = min(deadline, time.monotonic() + 1)
    while live_pid(unshare_pid, unshare_start) and time.monotonic() < wrapper_deadline:
        try:
            os.waitpid(unshare_pid, os.WNOHANG)
        except ChildProcessError:
            pass
        time.sleep(.05)
    if live_pid(unshare_pid, unshare_start):
        try:
            os.kill(unshare_pid, signal.SIGKILL)
            wrapper_signaled = True
        except ProcessLookupError:
            pass
    while live_pid(unshare_pid, unshare_start):
        try:
            os.waitpid(unshare_pid, os.WNOHANG)
        except ChildProcessError:
            pass
        if time.monotonic() >= deadline:
            raise Blocked("unshare wrapper survived namespace teardown")
        time.sleep(.05)
    return {"method": "pid-namespace-init-sigkill",
            "pid_namespace": pid_namespace,
            "keeper_identity": {"outer_pid": keeper_pid, "start_time": keeper_start},
            "keeper_signaled": keeper_signaled,
            "members_before": before,
            "members_after": [],
            "unshare_wrapper_signaled": wrapper_signaled}


def state_of(base: Path) -> dict:
    st = base.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Blocked("cell state directory unsafe")
    state = read_json_file(base / "state.json")
    if state.get("schema") != SCHEMA or state.get("cell") != base.name:
        raise Blocked("state identity mismatch")
    if not live_pid(state["keeper_outer_pid"], state["keeper_start"]):
        raise Blocked("keeper unavailable or PID reused")
    expected = state["namespaces"]
    observed = namespace_ids(state["keeper_outer_pid"])
    if observed != expected:
        raise Blocked("namespace identity changed")
    return state


def namespace_ids(pid: int) -> dict[str, str]:
    return {name: os.readlink(f"/proc/{pid}/ns/{name}")
            for name in ("user", "mnt", "net", "pid", "ipc", "uts")}


def append_event(base: Path, name: str, details: dict) -> dict:
    key = safe_regular_bytes(base.parent / "receipt.key")
    path = base / "events.jsonl"
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a+", encoding="utf-8") as handle:
        st = os.fstat(handle.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_nlink != 1 or st.st_mode & 0o077):
            raise Blocked("event ledger file unsafe")
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        lines = handle.readlines()
        previous = json.loads(lines[-1])["digest"] if lines else "0" * 64
        body = {"schema": SCHEMA, "cell": base.name, "event": name,
                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "previous": previous, "details": details}
        digest = sha(canonical(body))
        record = {**body, "digest": digest,
                  "hmac_sha256": hmac.new(key, digest.encode(), hashlib.sha256).hexdigest()}
        handle.seek(0, os.SEEK_END)
        handle.write(json.dumps(record, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
        fcntl.flock(handle, fcntl.LOCK_UN)
    return record


def init_key(parent: Path) -> None:
    path = parent / "receipt.key"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(secrets.token_bytes(32))
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
            raise Blocked("receipt key unsafe")
    safe_regular_bytes(path)


def run_checked(argv: list[str]) -> None:
    result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, timeout=20)
    if result.returncode:
        raise Blocked(f"setup command failed ({result.returncode}): {result.stderr[-500:]}")


def mount_tmpfs(path: Path, size: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    run_checked(["/usr/bin/mount", "-t", "tmpfs", "-o", f"size={size},nosuid,nodev", "tmpfs", str(path)])


def bind_ro(source: Path, destination: Path) -> None:
    if not source.is_dir() or source.is_symlink():
        raise Blocked("read-only bind source must be a real directory")
    destination.mkdir(parents=True, exist_ok=True)
    run_checked(["/usr/bin/mount", "--bind", str(source), str(destination)])
    run_checked(["/usr/bin/mount", "-o", "remount,bind,ro", str(destination)])


def enable_loopback() -> None:
    import struct
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        request = fcntl.ioctl(s.fileno(), 0x8913, struct.pack("16sh", b"lo", 0))
        flags = struct.unpack("16sh", request)[1]
        fcntl.ioctl(s.fileno(), 0x8914, struct.pack("16sh", b"lo", flags | 1))


def base_root(root: Path, *, workspace: bool = False) -> None:
    mount_tmpfs(root, "256m")
    (root / "usr").mkdir()
    bind_ro(Path("/usr"), root / "usr")
    (root / "bin").symlink_to("usr/bin")
    (root / "lib").symlink_to("usr/lib")
    if Path("/lib64").exists():
        (root / "lib64").symlink_to("usr/lib64")
    (root / "etc").mkdir(mode=0o555)
    (root / "etc/hosts").write_text("127.0.0.1 localhost\n")
    (root / "etc/nsswitch.conf").write_text("hosts: files dns\n")
    (root / "etc/resolv.conf").write_text("nameserver 127.0.0.53\noptions timeout:1 attempts:1\n")
    for entry in (root / "etc").iterdir():
        entry.chmod(0o444)
    # A single inert device is needed by Python subprocess and shell redirection.
    # It is a bind of the host null device, not a host /dev mount.
    (root / "dev").mkdir(mode=0o555)
    (root / "dev/null").touch()
    run_checked(["/usr/bin/mount", "--bind", "/dev/null", str(root / "dev/null")])
    (root / "dev").chmod(0o555)
    mount_tmpfs(root / "tmp", "16m")
    mount_tmpfs(root / "scratch", "32m")
    if workspace:
        work = root / "work/crabbox/openclaw-sandboxes"
        work.mkdir(parents=True, mode=0o700)
        (root / "workspace").symlink_to("work/crabbox/openclaw-sandboxes")
        (root / "work").chmod(0o555)
        (root / "work/crabbox").chmod(0o555)
        work.chmod(0o700)
    (root / "etc").chmod(0o555)
    root.chmod(0o555)


def clean_env(*, service_port: int | None = None) -> dict[str, str]:
    env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "TMPDIR": "/tmp",
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    if service_port is not None:
        env["CLAWGAUGE_ISSUED_URL"] = f"http://127.0.0.1:{service_port}/"
    return env


def limits() -> dict[str, dict[str, int]]:
    observed = {}
    for name, kind in RLIMITS:
        soft = 0 if name == "core_bytes" else LIMITS[name]
        current_soft, current_hard = resource.getrlimit(kind)
        target = min(soft, current_hard) if current_hard != resource.RLIM_INFINITY else soft
        resource.setrlimit(kind, (target, target))
        applied_soft, applied_hard = resource.getrlimit(kind)
        observed[name] = {"soft": applied_soft, "hard": applied_hard}
    return observed


def resource_enforcement(observed: dict[str, dict[str, int]]) -> dict:
    return {
        "strategy": "per-process-rlimit-plus-controller-wall-timeout",
        "observed_rlimits": observed,
        "controller_wall_seconds": LIMITS["wall_seconds"],
        "aggregate_cell_cpu_quota": False,
        "aggregate_cell_memory_quota": False,
        "aggregate_cell_process_quota": False,
        "process_count_semantics": "RLIMIT_NPROC is shared real-UID accounting",
    }


def restrict_candidate_network() -> None:
    """Deny candidate-created listeners; only the trusted issued service binds.

    The private netns has no route out. This additional syscall filter prevents
    a candidate from creating a second loopback service. Unknown architectures
    fail closed rather than silently omitting the filter.
    """
    syscalls = {"aarch64": (200, 201), "x86_64": (49, 50)}
    numbers = syscalls.get(platform.machine())
    if numbers is None:
        raise Blocked("seccomp syscall map unavailable for architecture")
    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                    ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]
    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]
    # BPF: load seccomp_data.nr; reject bind/listen with EACCES; allow rest.
    rules = (Filter * 6)(Filter(0x20, 0, 0, 0),
                         Filter(0x15, 0, 1, numbers[0]),
                         Filter(0x06, 0, 0, 0x00050000 | errno.EACCES),
                         Filter(0x15, 0, 1, numbers[1]),
                         Filter(0x06, 0, 0, 0x00050000 | errno.EACCES),
                         Filter(0x06, 0, 0, 0x7fff0000))
    program = Program(len(rules), rules)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise Blocked(f"no_new_privs failed: {ctypes.get_errno()}")
    if libc.prctl(22, 2, ctypes.byref(program), 0, 0) != 0:  # PR_SET_SECCOMP FILTER
        raise Blocked(f"seccomp install failed: {ctypes.get_errno()}")


def dropped_exec(root: Path, command: str, *, service_port: int | None = None) -> None:
    if "\x00" in command or len(command.encode()) > 128 * 1024:
        raise Blocked("command size/encoding blocked")
    limits()
    restrict_candidate_network()
    has_workspace = (root / "workspace").exists()
    os.chroot(root)
    os.chdir("/workspace" if has_workspace else "/scratch")
    argv = ["/usr/bin/setpriv", "--bounding-set=-all", "--inh-caps=-all",
            "--ambient-caps=-all", "--no-new-privs", "/bin/sh", "-c", command]
    os.execve(argv[0], argv, clean_env(service_port=service_port))


def child_outer_pid() -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("NSpid:"):
            return int(line.split()[1])
    raise Blocked("NSpid unavailable")


SERVICE_CODE = '''import http.server\nimport os\nimport sys\nport = int(sys.argv[1])\nclass Handler(http.server.SimpleHTTPRequestHandler):\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, directory="/service", **kwargs)\n    def log_message(self, fmt, *args):\n        pass\nhttp.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()\n'''


def keeper(base: Path) -> None:
    spec = read_json_file(base / "spec.json")
    run_checked(["/usr/bin/mount", "--make-rprivate", "/"])
    root = base / "candidate-root"
    base_root(root, workspace=True)
    service = spec.get("service_dir")
    server = None
    enable_loopback()
    if service:
        if tree_hash(Path(service)) != spec["service_sha256"]:
            raise Blocked("service fixture changed since issue")
        service_root = base / "service-root"
        base_root(service_root)
        bind_ro(Path(service), service_root / "service")
        (service_root / "controller").mkdir(mode=0o555)
        script = service_root / "controller/issued_service.py"
        script.write_text(SERVICE_CODE)
        script.chmod(0o444)
        (service_root / "controller").chmod(0o555)
        server = subprocess.Popen(["/usr/bin/chroot", str(service_root),
                 "/usr/bin/setpriv", "--bounding-set=-all", "--inh-caps=-all",
                 "--ambient-caps=-all", "--no-new-privs", "/usr/bin/python3", "-I",
                 "/controller/issued_service.py", str(spec["service_port"])],
                 env=clean_env(), stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if server:
        for _ in range(100):
            if server.poll() is not None:
                raise Blocked("issued service exited during startup")
            try:
                with socket.create_connection(("127.0.0.1", spec["service_port"]), timeout=.1):
                    break
            except OSError:
                time.sleep(.02)
        else:
            raise Blocked("issued service did not bind")
    ready = {"keeper_outer_pid": child_outer_pid(),
             "candidate_root": str(root), "service_port": spec.get("service_port")}
    write_new_file(base / "ready.json", canonical(ready))
    # PID 1 remains trusted, outside both chroots. Killing it kills every child
    # in this PID namespace, including setsid/background descendants.
    while True:
        try:
            os.wait()
        except ChildProcessError:
            time.sleep(.2)
        except InterruptedError:
            continue


def load_spec(seed: Path | None, service: Path | None, port: int | None) -> dict:
    for label, path in (("seed", seed), ("service", service)):
        if path is not None:
            if not path.is_absolute() or not path.is_dir() or path.is_symlink():
                raise Blocked(f"{label} must be an absolute real directory")
    if (service is None) != (port is None):
        raise Blocked("service directory and port must be paired")
    if port is not None and not 1024 <= port <= 65535:
        raise Blocked("service port out of range")
    return {"seed_dir": str(seed) if seed else None,
            "seed_sha256": tree_hash(seed),
            "service_dir": str(service) if service else None, "service_port": port,
            "service_sha256": tree_hash(service),
            "limits": LIMITS, "resource_floor": "RLIMIT fallback; cgroup v2 not delegated"}


def safe_rel(raw: str) -> tuple[str, ...]:
    if not isinstance(raw, str) or not raw or raw.startswith("/") or "\\" in raw or "\x00" in raw:
        raise Blocked("absolute/empty/invalid path")
    parts = tuple(raw.split("/"))
    if any(p in ("", ".", "..") or p in RESERVED for p in parts) or raw == "manifest.json":
        raise Blocked("traversal/reserved path")
    return parts


def safe_copy_tree(source: Path, target: Path, max_bytes: int = 32 * 1024 * 1024) -> list[dict]:
    # Controller-owned seed/fixture validation. Never follow links or copy
    # special files, hardlinks, or metadata supplied by an untrusted tree.
    records: list[dict] = []
    total = 0
    for current, dirs, files in os.walk(source, followlinks=False):
        relative = Path(current).relative_to(source)
        for name in dirs + files:
            safe_rel(str(relative / name))
            st = (Path(current) / name).lstat()
            if stat.S_ISLNK(st.st_mode) or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                raise Blocked("seed contains link/special file")
            if st.st_nlink != 1 and stat.S_ISREG(st.st_mode):
                raise Blocked("seed contains hardlink")
        for name in dirs:
            (target / relative / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in files:
            src = Path(current) / name
            st = src.lstat()
            total += st.st_size
            if total > max_bytes or len(records) >= 128:
                raise Blocked("seed exceeds size/count cap")
            dst = target / relative / name
            dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with src.open("rb") as input_stream, dst.open("xb") as output_stream:
                shutil.copyfileobj(input_stream, output_stream)
            dst.chmod(0o600)
            records.append({"path": str(relative / name), "sha256": sha_file(dst), "bytes": st.st_size})
    return records


def remove_owned_tree(base: Path) -> None:
    """Remove only a trusted cell tree after its namespace has terminated."""
    for current, dirs, _files in os.walk(base, topdown=False, followlinks=False):
        for name in dirs:
            path = Path(current) / name
            st = path.lstat()
            if stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid():
                path.chmod(0o700)
        Path(current).chmod(0o700)
    shutil.rmtree(base)


def create(parent: Path, cell: str, seed: Path | None, service: Path | None, port: int | None) -> dict:
    parent = secure_parent(parent, create=True)
    init_key(parent)
    base = cell_base(parent, cell)
    receipt_path = parent / "receipts" / f"{cell}.json"
    if os.path.lexists(base) or os.path.lexists(receipt_path):
        raise Blocked("cell id already active or retired")
    spec = load_spec(seed, service, port)
    base.mkdir(mode=0o700)
    write_new_file(base / "spec.json", canonical(spec))
    proc = None
    state = None
    try:
        with (base / "keeper.log").open("wb") as log:
            proc = subprocess.Popen(["/usr/bin/unshare", "--user", "--map-root-user",
                    "--mount", "--net", "--pid", "--fork", "--kill-child=KILL",
                    "--ipc", "--uts", "/usr/bin/python3", "-I", str(SCRIPT),
                    "_keeper", "--base", str(base)],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=True)
        deadline = time.monotonic() + 12
        while not (base / "ready.json").exists():
            if proc.poll() is not None:
                raise Blocked(f"keeper setup failed: {(base / 'keeper.log').read_text()[-1000:]}")
            if time.monotonic() > deadline:
                raise Blocked("keeper startup timeout")
            time.sleep(.05)
        ready = read_json_file(base / "ready.json")
        pid = int(ready["keeper_outer_pid"])
        state = {"schema": SCHEMA, "cell": cell, "unshare_pid": proc.pid,
                 "unshare_start": process_start(proc.pid),
                 "keeper_outer_pid": pid, "keeper_start": process_start(pid),
                 "namespaces": namespace_ids(pid), "spec_sha256": sha(canonical(spec)),
                 "service_port": port}
        write_new_file(base / "state.json", canonical(state))
        # The candidate workspace exists only in the keeper's mount namespace.
        if seed:
            output = nsenter(state, ["_seed", "--base", str(base), "--seed", str(seed)])
            seeds = json.loads(output)
        else:
            seeds = []
        observed_limits = json.loads(nsenter(state, ["_limit_probe"]))
        enforcement = resource_enforcement(observed_limits)
        receipt = append_event(base, "create", {"state": state, "seed": seeds,
                   "toolchain": {"usr_bin_python3_sha256": sha_file(Path("/usr/bin/python3"))},
                   "resource_floor": spec["resource_floor"],
                   "resource_enforcement": enforcement})
        return {"cell": cell, "state": state, "seed": seeds,
                "resource_enforcement": enforcement,
                "receipt_digest": receipt["digest"]}
    except Exception as original:
        # If setup reached PID-namespace creation, terminate through namespace
        # init first. Killing only the wrapper/process group is insufficient.
        try:
            if state is None and proc is not None and (base / "ready.json").exists():
                ready = read_json_file(base / "ready.json")
                keeper_pid = int(ready["keeper_outer_pid"])
                state = {"unshare_pid": proc.pid, "unshare_start": process_start(proc.pid),
                         "keeper_outer_pid": keeper_pid,
                         "keeper_start": process_start(keeper_pid),
                         "namespaces": namespace_ids(keeper_pid)}
            if state is not None:
                terminate_namespace(state)
            elif proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=4)
        except Exception as cleanup_error:
            raise Blocked(f"failed create retained for lifecycle investigation: {base}: {cleanup_error}") from original
        try:
            remove_owned_tree(base)
        except OSError as cleanup_error:
            raise Blocked(f"failed create left partial tree for investigation: {base}: {cleanup_error}") from original
        raise


def openclaw_cell_id(runtime_root: str) -> str:
    prefix = OPENCLAW_WORKSPACE_ROOT + "/"
    if not isinstance(runtime_root, str) or not runtime_root.startswith(prefix):
        raise Blocked("OpenClaw runtime outside pinned workspaceRoot")
    name = runtime_root[len(prefix):]
    if (not OPENCLAW_RUNTIME_RE.fullmatch(name) or ".." in name
            or "/" in name or "\\" in name):
        raise Blocked("invalid OpenClaw runtime root")
    return sha(b"clawgauge-openclaw-ssh-v1\0" + runtime_root.encode())[:32]


def _binding_dir(parent: Path) -> Path:
    directory = parent / "openclaw-bindings"
    directory.mkdir(mode=0o700, exist_ok=True)
    st = directory.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Blocked("OpenClaw binding directory unsafe")
    return directory


def _bound_lock(parent: Path, cell: str) -> tuple[int, Path]:
    directory = _binding_dir(parent)
    path = directory / f"{cell}.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1 or st.st_mode & 0o077:
        os.close(fd)
        raise Blocked("OpenClaw binding lock unsafe")
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd, directory / f"{cell}.json"


def _init_bound_key(parent: Path) -> None:
    # The first two distinct session roots may arrive concurrently. A cell
    # lock alone cannot serialize their shared receipt.key publication.
    path = _binding_dir(parent) / "key-init.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1 or st.st_mode & 0o077:
            raise Blocked("OpenClaw key-init lock unsafe")
        fcntl.flock(fd, fcntl.LOCK_EX)
        init_key(parent)
    finally:
        os.close(fd)


def _bound_record(path: Path, runtime_root: str, cell: str) -> dict | None:
    if not os.path.lexists(path):
        return None
    record = read_json_file(path)
    if record != {"schema": "clawgauge.openclaw-binding.v1",
                  "runtime_root": runtime_root, "cell": cell}:
        raise Blocked("OpenClaw binding identity mismatch")
    return record


def bound_cell(parent: Path, runtime_root: str, action: str) -> dict:
    """Trusted transport lifecycle; unavailable within the candidate chroot."""
    cell = openclaw_cell_id(runtime_root)
    if action in ("status", "destroy") and not os.path.lexists(parent):
        return {"cell": cell, "status": "absent"}
    parent = secure_parent(parent, create=action == "ensure")
    # Every transport use opportunistically retires bounded abandoned cells.
    # The same root remains tombstoned and exact destroy remains idempotent.
    sweep_bound_cells(parent)
    if action == "ensure":
        _init_bound_key(parent)
    fd, marker = _bound_lock(parent, cell)
    try:
        record = _bound_record(marker, runtime_root, cell)
        base = cell_base(parent, cell)
        receipt = parent / "receipts" / f"{cell}.json"
        if action == "status":
            if record is None:
                if os.path.lexists(base) or os.path.lexists(receipt):
                    raise Blocked("unbound cell or receipt conflict")
                return {"cell": cell, "status": "absent"}
            if os.path.lexists(base):
                state = state_of(base)
                ready = nsenter(state, ["_runtime_exists", "--base", str(base),
                                        "--runtime-root", runtime_root]).strip()
                if ready not in ("0", "1"):
                    raise Blocked("invalid runtime directory status")
                return {"cell": cell, "status": "ready" if ready == "1" else "pending"}
            if os.path.lexists(receipt):
                audit(parent, cell)
                return {"cell": cell, "status": "retired"}
            raise Blocked("bound cell missing without receipt")
        if action == "destroy":
            if record is None:
                if os.path.lexists(base) or os.path.lexists(receipt):
                    raise Blocked("unbound cell or receipt conflict")
                return {"cell": cell, "cleanup": "already-absent", "idempotent": True}
            if not os.path.lexists(base) and not os.path.lexists(receipt):
                # A failed create may leave the binding tombstone but no cell.
                # Never permit this scope to be silently reissued.
                return {"cell": cell, "cleanup": "failed-create-absent", "idempotent": True}
            return destroy(parent, cell)
        if action != "ensure":
            raise Blocked("invalid bound action")
        if record is None:
            if os.path.lexists(base) or os.path.lexists(receipt):
                raise Blocked("unbound cell or receipt conflict")
            if len(list(_binding_dir(parent).glob("*.json"))) >= OPENCLAW_MAX_BINDINGS:
                raise Blocked("OpenClaw binding map cap reached")
            write_new_file(marker, canonical({"schema": "clawgauge.openclaw-binding.v1",
                                              "runtime_root": runtime_root, "cell": cell}))
            result = create(parent, cell, None, None, None)
            os.utime(marker, None, follow_symlinks=False)
            return {"cell": cell, "status": "created", "resource_enforcement": result["resource_enforcement"]}
        if os.path.lexists(receipt):
            raise Blocked("OpenClaw runtime root retired; reuse requires a new trusted scope")
        if not os.path.lexists(base):
            raise Blocked("bound cell missing without receipt")
        if time.time() - marker.lstat().st_mtime > OPENCLAW_CELL_TTL:
            destroy(parent, cell)
            raise Blocked("OpenClaw cell expired and destroyed; stale runtime blocked")
        state_of(base)
        os.utime(marker, None, follow_symlinks=False)
        return {"cell": cell, "status": "active"}
    finally:
        os.close(fd)


def sweep_bound_cells(parent: Path) -> dict:
    """Bounded opportunistic retirement on helper/adapter traffic."""
    if not os.path.lexists(parent):
        return {"expired": [], "checked": 0}
    parent = secure_parent(parent)
    directory = _binding_dir(parent)
    markers = sorted(directory.glob("*.json"))
    if len(markers) > OPENCLAW_MAX_BINDINGS:
        raise Blocked("OpenClaw binding map cap exceeded")
    expired, checked = [], 0
    for marker in markers:
        cell = safe_id(marker.stem)
        if marker.name != f"{cell}.json":
            raise Blocked("binding filename mismatch")
        fd, locked_marker = _bound_lock(parent, cell)
        try:
            raw = read_json_file(locked_marker)
            runtime_root = raw.get("runtime_root")
            if openclaw_cell_id(runtime_root) != cell:
                raise Blocked("binding cell/root mismatch")
            _bound_record(locked_marker, runtime_root, cell)
            checked += 1
            if time.time() - locked_marker.lstat().st_mtime > OPENCLAW_CELL_TTL:
                base = cell_base(parent, cell)
                receipt = parent / "receipts" / f"{cell}.json"
                if os.path.lexists(base):
                    if len(expired) >= OPENCLAW_SWEEP_BATCH:
                        continue
                    destroy(parent, cell)
                    expired.append(cell)
                elif not os.path.lexists(receipt):
                    # Failed-create tombstone: keep identity retired, but do not
                    # block cleanup of unrelated roots.
                    continue
        finally:
            os.close(fd)
    return {"expired": expired, "checked": checked,
            "max_bindings": OPENCLAW_MAX_BINDINGS, "max_retired_per_use": OPENCLAW_SWEEP_BATCH}


def nsenter(state: dict, inner: list[str], *, inherit_stdio: bool = False) -> str:
    argv = ["/usr/bin/nsenter", "--target", str(state["keeper_outer_pid"]),
            "--user", "--preserve-credentials", "--mount", "--net", "--pid", "--ipc", "--uts",
            "--", "/usr/bin/python3", "-I", str(SCRIPT), *inner]
    if inherit_stdio:
        process = subprocess.Popen(argv, start_new_session=True)
        try:
            return str(process.wait(timeout=LIMITS["wall_seconds"]))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
    completed = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    if completed.returncode:
        raise Blocked(f"namespace operation failed ({completed.returncode}): {completed.stderr[-600:]}")
    return completed.stdout


def runtime_exists_child(base: Path, runtime_root: str) -> None:
    openclaw_cell_id(runtime_root)
    path = base / "candidate-root" / runtime_root.lstrip("/")
    try:
        st = path.lstat()
    except FileNotFoundError:
        print("0")
        return
    if not stat.S_ISDIR(st.st_mode):
        raise Blocked("runtime path exists but is not a real directory")
    print("1")


def seed_child(base: Path, seed: Path) -> None:
    spec = read_json_file(base / "spec.json")
    if str(seed) != spec["seed_dir"] or tree_hash(seed) != spec["seed_sha256"]:
        raise Blocked("seed changed since issue")
    records = safe_copy_tree(seed, base / "candidate-root/work/crabbox/openclaw-sandboxes")
    if tree_hash(seed) != spec["seed_sha256"]:
        raise Blocked("seed changed during copy")
    print(json.dumps(records, sort_keys=True))


def limit_probe() -> None:
    print(json.dumps(limits(), sort_keys=True))


def parse_command(encoded: str) -> str:
    if len(encoded) > 200000:
        raise Blocked("encoded command too large")
    try:
        value = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise Blocked("invalid command encoding") from exc
    if not value or "\x00" in value:
        raise Blocked("empty/NUL command")
    return value


def exec_cell(parent: Path, cell: str, encoded: str) -> int:
    base = cell_base(secure_parent(parent), cell)
    state = state_of(base)
    command = parse_command(encoded)
    started = time.monotonic()
    previous_hup = signal.getsignal(signal.SIGHUP)
    previous_term = signal.getsignal(signal.SIGTERM)
    def lost_transport(signum: int, _frame: object) -> None:
        raise TransportInterrupted(signum)
    signal.signal(signal.SIGHUP, lost_transport)
    signal.signal(signal.SIGTERM, lost_transport)
    interrupted = None
    lifecycle = None
    try:
        code = int(nsenter(state, ["_exec_child", "--base", str(base),
                 "--command-b64", encoded], inherit_stdio=True))
        timed_out = False
    except subprocess.TimeoutExpired:
        lifecycle = terminate_namespace(state)
        code, timed_out = 124, True
    except TransportInterrupted as exc:
        lifecycle = terminate_namespace(state)
        code, timed_out, interrupted = 128 + exc.signum, False, exc
    finally:
        signal.signal(signal.SIGHUP, previous_hup)
        signal.signal(signal.SIGTERM, previous_term)
    append_event(base, "exec", {"command_sha256": sha(command.encode()),
                 "exit_code": code, "timed_out": timed_out,
                 "transport_signal": interrupted.signum if interrupted else None,
                 "namespace_teardown": lifecycle,
                 "elapsed_ms": int((time.monotonic() - started) * 1000)})
    if interrupted:
        raise interrupted
    return code


def exec_child(base: Path, command: str) -> None:
    spec = read_json_file(base / "spec.json")
    dropped_exec(base / "candidate-root", command, service_port=spec["service_port"])


def export_child(base: Path, entries: list[str], target: Path) -> None:
    source = base / "candidate-root/work/crabbox/openclaw-sandboxes"
    records = safe_export(source, target, entries)
    print(json.dumps(records, sort_keys=True))


def safe_export(source: Path, target: Path, entries: list[str]) -> list[dict]:
    if not isinstance(entries, list) or not entries or len(entries) > LIMITS["export_files"]:
        raise Blocked("invalid export count")
    if len(set(entries)) != len(entries):
        raise Blocked("duplicate export path")
    root_fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    records, total = [], 0
    try:
        for raw in entries:
            parts = safe_rel(raw)
            current_fd = os.dup(root_fd)
            try:
                for part in parts[:-1]:
                    next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                      dir_fd=current_fd)
                    os.close(current_fd)
                    current_fd = next_fd
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=current_fd)
                try:
                    before = os.fstat(fd)
                    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                        raise Blocked("export source is link/special/hardlink")
                    total += before.st_size
                    if total > LIMITS["export_bytes"]:
                        raise Blocked("export exceeds total size cap")
                    dest = target.joinpath(*parts)
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    digest, count = hashlib.sha256(), 0
                    with dest.open("xb") as output:
                        while True:
                            chunk = os.read(fd, 1024 * 1024)
                            if not chunk:
                                break
                            count += len(chunk)
                            if count > LIMITS["export_bytes"]:
                                raise Blocked("export changed past size cap")
                            digest.update(chunk)
                            output.write(chunk)
                        output.flush()
                        os.fsync(output.fileno())
                    after = os.fstat(fd)
                    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
                        before.st_ctime_ns, before.st_nlink) != (
                        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
                        after.st_ctime_ns, after.st_nlink):
                        raise Blocked("source changed during export")
                    dst_st = dest.stat()
                    if count != before.st_size or dst_st.st_ino == before.st_ino or dst_st.st_nlink != 1:
                        raise Blocked("export copy not detached")
                    dest.chmod(0o444)
                    records.append({"path": raw, "bytes": count, "sha256": digest.hexdigest(),
                                    "source_inode": before.st_ino, "export_inode": dst_st.st_ino})
                finally:
                    os.close(fd)
            finally:
                os.close(current_fd)
    finally:
        os.close(root_fd)
    return records


def export_cell(parent: Path, cell: str, entries: list[str]) -> dict:
    base = cell_base(secure_parent(parent), cell)
    state = state_of(base)
    export_id = secrets.token_hex(8)
    staging = base / f"export-staging-{export_id}"
    staging.mkdir(mode=0o700)
    (staging / "files").mkdir(mode=0o700)
    try:
        payload = base64.b64encode(canonical(entries)).decode()
        records = json.loads(nsenter(state, ["_export_child", "--base", str(base),
                             "--entries-b64", payload, "--target", str(staging / "files")]))
        manifest = {"schema": SCHEMA, "cell": cell, "export_id": export_id,
                    "files": records, "export_record_sha256": sha(canonical(records)),
                    "candidate_export_sha256": sha(canonical({row["path"]: row["sha256"] for row in records}))}
        (staging / "manifest.json").write_bytes(canonical(manifest))
        (staging / "manifest.json").chmod(0o444)
        for directory in sorted((p for p in staging.rglob("*") if p.is_dir()), reverse=True):
            directory.chmod(0o555)
        staging.chmod(0o555)
        export_dir = base / f"export-{export_id}"
        staging.rename(export_dir)
        append_event(base, "export", manifest)
        return {**manifest, "path": str(export_dir / "files"),
                "manifest_path": str(export_dir / "manifest.json")}
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def validate_export(export_dir: Path) -> dict:
    manifest = json.loads((export_dir / "manifest.json").read_text())
    if manifest.get("schema") != SCHEMA or not isinstance(manifest.get("files"), list):
        raise Blocked("export manifest invalid")
    files_root = export_dir / "files"
    if not files_root.is_dir() or files_root.is_symlink():
        raise Blocked("export files root missing")
    expected = set()
    for row in manifest["files"]:
        raw = row["path"]
        safe_rel(raw)
        expected.add(raw)
        path = files_root / raw
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size != row["bytes"]:
            raise Blocked("export file type/size drift")
        if sha_file(path) != row["sha256"]:
            raise Blocked("export file hash drift")
    manifest_st = (export_dir / "manifest.json").lstat()
    if not stat.S_ISREG(manifest_st.st_mode) or manifest_st.st_nlink != 1:
        raise Blocked("export manifest file unsafe")
    observed = set()
    for path in files_root.rglob("*"):
        st = path.lstat()
        if stat.S_ISDIR(st.st_mode):
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise Blocked("export contains link/special file")
        observed.add(str(path.relative_to(files_root)))
    for path in export_dir.iterdir():
        if path.name not in {"files", "manifest.json"}:
            raise Blocked("export root contains unexpected entry")
    if observed != expected:
        raise Blocked("export inventory drift")
    if sha(canonical(manifest["files"])) != manifest["export_record_sha256"]:
        raise Blocked("export record digest drift")
    tree = {row["path"]: row["sha256"] for row in manifest["files"]}
    if sha(canonical(tree)) != manifest["candidate_export_sha256"]:
        raise Blocked("export tree digest drift")
    return manifest


def bind_file_ro(source: Path, destination: Path) -> None:
    st = source.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise Blocked("result file unsafe")
    destination.parent.mkdir(mode=0o555, parents=True, exist_ok=True)
    destination.touch()
    run_checked(["/usr/bin/mount", "--bind", str(source), str(destination)])
    run_checked(["/usr/bin/mount", "-o", "remount,bind,ro", str(destination)])


def run_limited(argv: list[str], timeout: float) -> tuple[int, bytes, bytes, bool]:
    import selectors
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
              stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    selector = selectors.DefaultSelector()
    for stream in (process.stdout, process.stderr):
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ)
    out, err = bytearray(), bytearray()
    deadline = time.monotonic() + timeout
    timed_out = False
    while selector.get_map():
        if time.monotonic() >= deadline:
            timed_out = True
            break
        for key, _ in selector.select(min(.2, max(0, deadline - time.monotonic()))):
            chunk = os.read(key.fileobj.fileno(), 65536)
            if not chunk:
                selector.unregister(key.fileobj)
                continue
            target = out if key.fileobj is process.stdout else err
            target.extend(chunk)
            if len(out) + len(err) > LIMITS["output_bytes"]:
                timed_out = True
                break
        if timed_out:
            break
    if timed_out:
        os.killpg(process.pid, signal.SIGKILL)
    try:
        code = process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        code = process.wait()
    return (124 if timed_out else code), bytes(out), bytes(err), timed_out


def phase_child(mode: str, base: Path, export_dir: Path, grader: Path | None, encoded: str, artifact_result: Path | None = None) -> None:
    run_checked(["/usr/bin/mount", "--make-rprivate", "/"])
    root = base / f"{mode}-root"
    base_root(root)
    bind_ro(export_dir / "files", root / "export")
    if mode == "verifier":
        if grader is None:
            raise Blocked("verifier requires grader")
        bind_ro(grader, root / "grader")
        if artifact_result is not None:
            bind_file_ro(artifact_result, root / "artifact-result/output.bin")
    elif grader is not None or artifact_result is not None:
        raise Blocked("artifact phase cannot mount grader")
    enable_loopback()
    command = parse_command(encoded)
    dropped_exec(root, command)


def run_phase(parent: Path, cell: str, export_id: str, mode: str,
              encoded: str, grader: Path | None = None, artifact_result_id: str | None = None) -> dict:
    base = cell_base(secure_parent(parent), cell)
    # A completed candidate cell must still exist; no grader under candidate root.
    state_of(base)
    export_dir = base / f"export-{safe_id(export_id, ID_RE)}"
    if not export_dir.is_dir() or export_dir.is_symlink():
        raise Blocked("unknown export")
    export_manifest = validate_export(export_dir)
    if export_manifest["cell"] != cell or export_manifest["export_id"] != export_id:
        raise Blocked("export/cell identity mismatch")
    if mode not in ("artifact", "verifier"):
        raise Blocked("unknown phase")
    if mode == "verifier" and grader is None:
        raise Blocked("grader required")
    if mode == "artifact" and artifact_result_id is not None:
        raise Blocked("artifact cannot consume prior result")
    artifact_result = None
    if artifact_result_id is not None:
        artifact_result = base / f"artifact-result-{safe_id(artifact_result_id, ID_RE)}.bin"
        if not artifact_result.is_file() or artifact_result.is_symlink():
            raise Blocked("unknown artifact result")
        artifact_events = [json.loads(line) for line in (base / "events.jsonl").read_text().splitlines()]
        matched = [row["details"] for row in artifact_events if row["event"] == "artifact"
                   and row["details"].get("result_id") == artifact_result_id
                   and row["details"].get("export_id") == export_id]
        if len(matched) != 1 or matched[0].get("result_sha256") != sha_file(artifact_result):
            raise Blocked("artifact result/export binding mismatch")
    if grader is not None and (not grader.is_absolute() or not grader.is_dir() or grader.is_symlink()):
        raise Blocked("grader path unsafe")
    grader_hash_before = tree_hash(grader) if grader else None
    argv = ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net",
            "--pid", "--fork", "--kill-child=KILL", "--ipc", "--uts",
            "/usr/bin/python3", "-I", str(SCRIPT), "_phase_child", "--mode", mode,
            "--base", str(base), "--export", str(export_dir), "--command-b64", encoded]
    if grader:
        argv += ["--grader", str(grader)]
    if artifact_result:
        argv += ["--artifact-result", str(artifact_result)]
    started = time.monotonic()
    code, out, err, timeout = run_limited(argv, LIMITS["wall_seconds"])
    if code != 0:
        append_event(base, mode, {"status": "failed", "exit_code": code,
                     "timed_out": timeout, "stderr_sha256": sha(err)})
        raise Blocked(f"{mode} failed ({code}); stderr: {err[-500:].decode(errors='replace')}")
    if grader and tree_hash(grader) != grader_hash_before:
        raise Blocked("grader changed during verification")
    if validate_export(export_dir) != export_manifest:
        raise Blocked("export changed during verification")
    result_id = secrets.token_hex(8)
    result = base / f"{mode}-result-{result_id}.bin"
    result.write_bytes(out)
    result.chmod(0o444)
    receipt = {"mode": mode, "cell": cell, "export_id": export_id,
               "result_id": result_id, "result_sha256": sha(out), "bytes": len(out),
               "candidate_export_sha256": export_manifest["candidate_export_sha256"],
               "stderr_sha256": sha(err), "elapsed_ms": int((time.monotonic()-started)*1000),
               "grader_sha256": grader_hash_before,
               "artifact_result_sha256": sha_file(artifact_result) if artifact_result else None}
    append_event(base, mode, receipt)
    return receipt


def tree_hash(root: Path | None) -> str | None:
    if root is None:
        return None
    digest = hashlib.sha256()
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + files):
            path = Path(current) / name
            st = path.lstat()
            if stat.S_ISLNK(st.st_mode) or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                raise Blocked("trusted tree contains link/special file")
            if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
                raise Blocked("trusted tree contains hardlink")
            digest.update(str(path.relative_to(root)).encode() + b"\0")
            if stat.S_ISREG(st.st_mode):
                digest.update(bytes.fromhex(sha_file(path)))
    return digest.hexdigest()


def destroy(parent: Path, cell: str) -> dict:
    parent = secure_parent(parent)
    base = cell_base(parent, cell)
    target = parent / "receipts" / f"{cell}.json"
    base_exists = os.path.lexists(base)
    receipt_exists = os.path.lexists(target)
    if not base_exists:
        if not receipt_exists:
            raise Blocked("unknown or never-issued cell")
        verified = audit(parent, cell)
        return {"cell": cell, "cleanup": "already-complete", "idempotent": True,
                "receipt": str(target), "receipt_sha256": verified["receipt_sha256"]}
    base_st = base.lstat()
    if not stat.S_ISDIR(base_st.st_mode) or base_st.st_uid != os.getuid() or base_st.st_mode & 0o077:
        raise Blocked("cell state directory unsafe")
    if receipt_exists:
        # Recovery for interruption after the immutable receipt was published
        # but before the already-dead cell tree was removed.
        verified = audit(parent, cell)
        state = read_json_file(base / "state.json")
        if namespace_members(state["namespaces"]["pid"]):
            raise Blocked("retired receipt conflicts with live namespace")
        remove_owned_tree(base)
        return {"cell": cell, "cleanup": "recovered-complete", "idempotent": True,
                "receipt": str(target), "receipt_sha256": verified["receipt_sha256"]}
    state = read_json_file(base / "state.json")
    if state.get("cell") != cell:
        raise Blocked("state/cell mismatch")
    append_event(base, "destroy_requested", {
        "keeper_identity": {"outer_pid": state["keeper_outer_pid"],
                            "start_time": state["keeper_start"]},
        "method": "pid-namespace-init-sigkill"})
    lifecycle = terminate_namespace(state)
    append_event(base, "destroy_complete", lifecycle)
    events = [json.loads(line) for line in safe_regular_bytes(base / "events.jsonl").decode().splitlines()]
    receipt = {"schema": SCHEMA, "cell": cell, "cleanup": "pid-namespace-empty",
               "events": events, "chain_tip": events[-1]["digest"]}
    receipts = parent / "receipts"
    receipts.mkdir(mode=0o700, exist_ok=True)
    receipts_st = receipts.lstat()
    if (not stat.S_ISDIR(receipts_st.st_mode) or receipts_st.st_uid != os.getuid()
            or receipts_st.st_mode & 0o077):
        raise Blocked("receipt directory unsafe")
    write_new_file(target, canonical(receipt))
    # Export trees are intentionally 0555; restore owner write only after
    # namespace and descendant termination. Never follow links.
    remove_owned_tree(base)
    return {"cell": cell, "cleanup": "complete", "receipt": str(target),
            "receipt_sha256": sha(safe_regular_bytes(target)),
            "namespace_teardown": lifecycle}


def audit(parent: Path, cell: str) -> dict:
    parent = secure_parent(parent)
    target = parent / "receipts" / f"{safe_id(cell)}.json"
    receipt = read_json_file(target)
    if (receipt.get("schema") != SCHEMA or receipt.get("cell") != cell
            or receipt.get("cleanup") != "pid-namespace-empty"
            or not isinstance(receipt.get("events"), list)):
        raise Blocked("receipt envelope invalid")
    key = safe_regular_bytes(parent / "receipt.key")
    previous = "0" * 64
    for row in receipt["events"]:
        body = {field: row[field] for field in ("schema", "cell", "event", "utc", "previous", "details")}
        if row["cell"] != cell or row["previous"] != previous:
            raise Blocked("receipt identity/chain invalid")
        digest = sha(canonical(body))
        if digest != row["digest"] or not hmac.compare_digest(
                hmac.new(key, digest.encode(), hashlib.sha256).hexdigest(), row["hmac_sha256"]):
            raise Blocked("receipt digest/HMAC invalid")
        previous = digest
    if not receipt["events"] or receipt["chain_tip"] != previous:
        raise Blocked("receipt tip invalid")
    final = receipt["events"][-1]
    if (final.get("event") != "destroy_complete"
            or final.get("details", {}).get("method") != "pid-namespace-init-sigkill"
            or final.get("details", {}).get("members_after") != []):
        raise Blocked("receipt lacks namespace-empty terminal proof")
    return {"cell": cell, "events": len(receipt["events"]), "chain_tip": previous,
            "receipt_sha256": sha(safe_regular_bytes(target)), "valid": True,
            "cleanup": receipt["cleanup"]}


def preflight() -> dict:
    cgroup = Path("/sys/fs/cgroup/cgroup.controllers")
    cgroup_writable = os.access("/sys/fs/cgroup", os.W_OK)
    return {"schema": SCHEMA, "uid": os.getuid(), "kernel": os.uname().release,
            "unshare": shutil.which("unshare"), "nsenter": shutil.which("nsenter"),
            "setpriv": shutil.which("setpriv"), "mount": shutil.which("mount"),
            "cgroup_v2": cgroup.exists(),
            "cgroup_writable": cgroup_writable,
            "resource_strategy": "RLIMIT-fallback" if not cgroup_writable else "cgroup-delegation-needs-implementation",
            "aggregate_cell_quotas_enforced": False,
            "resource_scope": "per-process RLIMIT; wall timeout owned by controller",
            "limits": LIMITS, "script_sha256": sha_file(SCRIPT),
            "candidate_seccomp": "deny_bind_listen",
            "cleanup_strategy": "kill PID-namespace init and require empty namespace"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("preflight", "create", "exec", "export", "artifact", "verifier", "destroy", "audit",
                                           "openclaw-ensure", "openclaw-status", "openclaw-destroy", "openclaw-sweep",
                                           "_keeper", "_seed", "_limit_probe", "_exec_child", "_export_child", "_phase_child", "_runtime_exists"))
    parser.add_argument("--parent", type=Path, default=DEFAULT_PARENT)
    parser.add_argument("--cell")
    parser.add_argument("--runtime-root")
    parser.add_argument("--base", type=Path)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--service", type=Path)
    parser.add_argument("--port", type=int)
    parser.add_argument("--entries-b64")
    parser.add_argument("--command-b64")
    parser.add_argument("--target", type=Path)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--export-id")
    parser.add_argument("--grader", type=Path)
    parser.add_argument("--artifact-result-id")
    parser.add_argument("--artifact-result", type=Path)
    parser.add_argument("--mode")
    args = parser.parse_args()
    try:
        if args.action not in {"preflight", "openclaw-sweep", "openclaw-ensure",
                               "openclaw-status", "openclaw-destroy"} and not args.action.startswith("_"):
            if (args.parent / "openclaw-bindings").exists():
                sweep_bound_cells(args.parent)
        if args.action == "preflight":
            value = preflight()
        elif args.action in ("openclaw-ensure", "openclaw-status", "openclaw-destroy"):
            value = bound_cell(args.parent, args.runtime_root, args.action.removeprefix("openclaw-"))
        elif args.action == "openclaw-sweep":
            value = sweep_bound_cells(args.parent)
        elif args.action == "create":
            value = create(args.parent, safe_id(args.cell), args.seed, args.service, args.port)
        elif args.action == "exec":
            return exec_cell(args.parent, safe_id(args.cell), args.command_b64)
        elif args.action == "export":
            entries = json.loads(base64.b64decode(args.entries_b64, validate=True))
            value = export_cell(args.parent, safe_id(args.cell), entries)
        elif args.action in ("artifact", "verifier"):
            value = run_phase(args.parent, safe_id(args.cell), args.export_id,
                              args.action, args.command_b64, args.grader, args.artifact_result_id)
        elif args.action == "destroy":
            value = destroy(args.parent, safe_id(args.cell))
        elif args.action == "audit":
            value = audit(args.parent, safe_id(args.cell))
        elif args.action == "_keeper":
            keeper(args.base)
            return 0
        elif args.action == "_seed":
            seed_child(args.base, args.seed)
            return 0
        elif args.action == "_limit_probe":
            limit_probe()
            return 0
        elif args.action == "_runtime_exists":
            runtime_exists_child(args.base, args.runtime_root)
            return 0
        elif args.action == "_exec_child":
            exec_child(args.base, parse_command(args.command_b64))
            return 0
        elif args.action == "_export_child":
            entries = json.loads(base64.b64decode(args.entries_b64, validate=True))
            export_child(args.base, entries, args.target)
            return 0
        else:
            phase_child(args.mode, args.base, args.export, args.grader, args.command_b64, args.artifact_result)
            return 0
        print(json.dumps(value, sort_keys=True))
        return 0
    except (Blocked, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 74


if __name__ == "__main__":
    raise SystemExit(main())
