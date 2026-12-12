#!/usr/bin/env python3
"""Inactive OpenClaw 2026.9.6 SSH-to-cell adapter; no provider or Gateway hooks.

Only OpenClaw's pinned generated transport shapes can select a runtime root.
The candidate command itself is never searched for a root. The pre-existing
explicit CLAWGAUGE_CELL_ID shim is deliberately unchanged.
"""
from __future__ import annotations

import hashlib
import fcntl
import json
import os
import posixpath
import re
import shlex
import stat
import subprocess
import sys
import time
from pathlib import Path

from clawgauge_ssh_contained import (IDENTITY, KNOWN_HOSTS, REAL_SSH, REMOTE_HELPER,
                                    REMOTE_PARENT, TARGET, build_ssh_argv)

WORKSPACE_ROOT = "/work/crabbox/openclaw-sandboxes"
BACKEND = Path("~/.npm-global/lib/node_modules/openclaw/dist/ssh-backend-CErX-1SG.mjs")
BACKEND_SHA256 = "f3b0ea28e0e33cbfd44e41c1a403e70d94181fdca5eb926310575e1e549c5518"
MAP_ROOT = Path("~/.openclaw/state/clawgauge-openclaw-ssh")
RUNTIME_RE = re.compile(r"openclaw-ssh-(?:workspace-[a-f0-9]{32}|[a-z0-9][a-z0-9._-]{0,31}-[a-f0-9]{1,8})\Z")
STAGE_RE = re.compile(r"(?P<root>.+)\.bootstrap-[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\Z")
EXEC_RE = re.compile(r"/tmp/openclaw-sandbox-exec-([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})\Z")
SCRIPT_SHA = {
    "upload": "7ea1578c92c0170606147502d1aabfcf4509ca055cd8d62928a56005c75e23ea",
    "clear": "0842c1755349c63d6ceb69daa9cb283c24cdbf21364e9eebfa22aa60f61591dc",
    "publish": "56fad74fa8a9f78cfc5eaa72feaf36a8c5ce14991522f657649734e53202c07d",
    "stage-cleanup": "086c3375702aee91c947a49e30fe1b4c3f93fba2f9f9a7d0000420d24ed0657b",
    "workdir": "61b86b903e429d5cb7a6fae81e8248cb7ea28e2ebec524a2e96f2e7d0e62a175",
    # Six exact runRemoteShellScript templates in the pinned OpenClaw backend.
    "fs-canonical": "3680408e8f0b6a16993ac18daa59ccf441788296bbfeb77127a6db45497a4176",
    "fs-pinned-root": "f30c3adc6f780a25ef1450db494f00e8778ef919843c5611eb6109bd5e98752b",
    "fs-stat": "3d6637aa2b90b921cf83bd9f7d4a2a9bd3eeadd4973be8d12a141554cacf6d85",
    "fs-exists": "359b457241b716800ca8dd217c7f37fddc34b8fd38f8b52a56739f95f7dfae0f",
    "fs-hardlink": "f5358d5e83af73769a9cfb82f37e51e9373993d86e64b4efc4ebd7c1c6987c15",
    "fs-mutation": "b7201689c492e4d19dcc58bb272902d962ff053d35321713b30cb1a4e4b5ec00",
}
CHECK_SCRIPT = 'if [ -d "$1" ]; then printf "1\\n"; else printf "0\\n"; fi'
STAGE_SCRIPT = 'mkdir -p -- "$1" && (umask 077; mkdir -- "$2")'
EXEC_STAGE_SCRIPT = 'umask 077 && mkdir -- "$1" && cat > "$1/exec.sh" && chmod 700 "$1/exec.sh"'
EXEC_CLEANUP_SCRIPT = 'rm -rf -- "$1"'
REMOVE_SCRIPT = EXEC_CLEANUP_SCRIPT
MAP_TTL = 24 * 60 * 60
MAX_MAPS = 256
MAX_MAP_SWEEP_SCAN = 4096
FS_SCRIPT_ARITY = {"fs-canonical": (3, 3), "fs-pinned-root": (1, 1),
                   "fs-stat": (1, 1), "fs-exists": (1, 1),
                   "fs-hardlink": (1, 1), "fs-mutation": (3, 8)}
FS_MUTATION_LENGTHS = {"read": {4, 5}, "write": {5}, "create": {5},
                       "mkdirp": {3}, "readdir": {3}, "remove": {6},
                       "copy": {8}, "rename": {8}}



class Blocked(ValueError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def runtime_root(value: str) -> str:
    if not isinstance(value, str) or not value.startswith(WORKSPACE_ROOT + "/"):
        raise Blocked("runtime outside pinned workspaceRoot")
    name = value[len(WORKSPACE_ROOT) + 1:]
    if not RUNTIME_RE.fullmatch(name) or ".." in name or "/" in name or "\\" in name:
        raise Blocked("invalid OpenClaw-generated runtime root")
    return value


def scoped_path(value: str, *, allow_stage: bool = False) -> str:
    if not value or not value.startswith("/") or "\\" in value or posixpath.normpath(value) != value:
        raise Blocked("noncanonical remote path")
    for part in value.split("/"):
        if part in (".", ".."):
            raise Blocked("remote path traversal")
    head = value[len(WORKSPACE_ROOT) + 1:].split("/", 1)[0] if value.startswith(WORKSPACE_ROOT + "/") else ""
    if allow_stage and (m := STAGE_RE.fullmatch(WORKSPACE_ROOT + "/" + head)):
        return runtime_root(m.group("root"))
    return runtime_root(WORKSPACE_ROOT + "/" + head)


def stage_root(value: str) -> str:
    match = STAGE_RE.fullmatch(value)
    if not match:
        raise Blocked("invalid bootstrap stage")
    return runtime_root(match.group("root"))


def cell_id(root: str) -> str:
    return digest(b"clawgauge-openclaw-ssh-v1\0" + runtime_root(root).encode())[:32]


def _secure_file(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1 or st.st_mode & 0o077:
            raise Blocked("untrusted OpenClaw SSH config/map file")
        data = os.read(fd, 256 * 1024 + 1)
        if len(data) > 256 * 1024:
            raise Blocked("trusted file oversized")
        return data
    finally:
        os.close(fd)


def validate_config(path: str) -> None:
    config = Path(path)
    if not config.is_absolute() or config.resolve(strict=True) != config:
        raise Blocked("SSH config path is not canonical and symlink-free")
    if config.name != "config" or not config.parent.name.startswith("openclaw-sandbox-ssh-"):
        raise Blocked("not an OpenClaw temporary SSH config")
    parent = config.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise Blocked("unsafe temporary SSH config directory")
    expected = ("Host openclaw-sandbox\n"
                "  HostName 192.168.64.2\n"
                "  Port 22\n"
                "  BatchMode yes\n"
                "  ConnectTimeout 5\n"
                "  ServerAliveInterval 15\n"
                "  ServerAliveCountMax 3\n"
                "  StrictHostKeyChecking yes\n"
                "  UpdateHostKeys no\n"
                "  User crabbox\n"
                f"  UserKnownHostsFile {shlex.quote(KNOWN_HOSTS) if ' ' not in KNOWN_HOSTS else chr(34)+KNOWN_HOSTS+chr(34)}\n"
                f"  IdentityFile {shlex.quote(IDENTITY) if ' ' not in IDENTITY else chr(34)+IDENTITY+chr(34)}\n"
                "  IdentitiesOnly yes\n")
    if _secure_file(config) != expected.encode():
        raise Blocked("SSH target/identity/known-hosts/options mismatch")


def require_pinned_backend() -> None:
    """Retired/missing hashed bundles are an explicit compatibility hold."""
    try:
        matched = REAL_SSH.is_file() and digest(BACKEND.read_bytes()) == BACKEND_SHA256
    except OSError as exc:
        raise Blocked("pinned OpenClaw backend unavailable; adapter requalification required") from exc
    if not matched:
        raise Blocked("system SSH or pinned OpenClaw backend changed")


def parse_argv(argv: list[str]) -> tuple[bool, str]:
    if len(argv) != 7 or argv[0] != "-F" or argv[2] not in ("-T", "-tt") or argv[3] != "-o" or argv[5] != "openclaw-sandbox":
        raise Blocked("not exact OpenClaw SSH argv")
    tty = argv[2] == "-tt"
    if argv[4] != ("RequestTTY=force" if tty else "RequestTTY=no"):
        raise Blocked("TTY policy mismatch")
    validate_config(argv[1])
    command = argv[6]
    if not command or "\0" in command or len(command.encode()) > 128 * 1024:
        raise Blocked("remote command size/encoding invalid")
    require_pinned_backend()
    return tty, command


def _one_root(paths: list[str], *, allow_stage: bool = False) -> str:
    roots = {scoped_path(path, allow_stage=allow_stage) for path in paths}
    if len(roots) != 1:
        raise Blocked("ambiguous/multiple/cross-root command")
    return roots.pop()


def _sha(script: str, name: str) -> None:
    if digest(script.encode()) != SCRIPT_SHA[name]:
        raise Blocked(f"OpenClaw {name} script changed")


def top_level_lines(script: str) -> list[str]:
    lines, start, quote, escape = [], 0, None, False
    for i, char in enumerate(script):
        if escape:
            escape = False
            continue
        if char == "\\" and quote != "'":
            escape = True
            continue
        if quote:
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == "\n":
            lines.append(script[start:i])
            start = i + 1
    if quote or escape:
        raise Blocked("unbalanced staged exec script")
    lines.append(script[start:])
    return lines


def root_from_exec_script(data: bytes, remote_dir: str) -> str:
    if len(data) > 256 * 1024 or b"\0" in data:
        raise Blocked("staged exec script oversized/invalid")
    try:
        lines = top_level_lines(data.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise Blocked("staged exec script not UTF-8") from exc
    if len(lines) < 4 or lines[:2] != ["#!/bin/sh", "set -e"] or lines[-1] != "":
        raise Blocked("not OpenClaw staged exec script")
    if lines[2] != "rm -rf -- " + shlex.quote(remote_dir):
        # OpenClaw's shellEscape always uses single quotes, even for safe paths.
        if lines[2] != "rm -rf -- '" + remote_dir + "'":
            raise Blocked("exec script cleanup target mismatch")
    for line in lines[3:-2]:
        if not re.fullmatch(r"export [A-Za-z_][A-Za-z0-9_]*=.+", line):
            raise Blocked("unsupported exec environment line")
    parts = shlex.split(lines[-2])
    if len(parts) != 4 or parts[:3] != ["exec", "/bin/sh", "-c"]:
        raise Blocked("not OpenClaw exec payload")
    payload = parts[3]
    match = re.match(r"\Acd '([^']+)' && (?=.)", payload)
    if not match:
        raise Blocked("missing trusted OpenClaw workdir scaffold")
    workdir = match.group(1)
    root = scoped_path(workdir)
    if not (workdir == root + "/workspace" or workdir.startswith(root + "/workspace/")
            or workdir == root + "/agent" or workdir.startswith(root + "/agent/")):
        raise Blocked("exec workdir outside runtime mounts")
    return root


def exec_dir(value: str) -> str:
    if not EXEC_RE.fullmatch(value):
        raise Blocked("invalid OpenClaw exec staging path")
    return value


def _fs_root(name: str, rest: list[str]) -> str:
    if name == "fs-canonical":
        if rest[1] not in ("0", "1"):
            raise Blocked("invalid canonical-path option")
        return _one_root([rest[0], rest[2]])
    if name != "fs-mutation":
        return _one_root(rest)
    op = rest[0]
    if op not in FS_MUTATION_LENGTHS or len(rest) not in FS_MUTATION_LENGTHS[op]:
        raise Blocked("unsupported file-bridge mutation argv")
    roots = [rest[1], rest[4]] if op in ("copy", "rename") else [rest[1]]
    # The pinned guest mutation engine resolves relative entries beneath these
    # absolute mount roots. Do not admit traversal or absolute suffixes here.
    suffixes = [part for index, part in enumerate(rest[2:])
                if index + 2 not in ({4} if op in ("copy", "rename") else set())]
    for part in suffixes:
        if part.startswith("/") or "\\" in part or any(piece in (".", "..") for piece in part.split("/")):
            raise Blocked("file-bridge relative entry escaped root")
    if op == "read" and len(rest) == 5 and not rest[4].isdigit():
        raise Blocked("invalid file read bound")
    if op in ("write", "create", "remove", "copy", "rename"):
        flags = rest[-2:] if op == "remove" else rest[-1:]
        if any(value not in ("0", "1") for value in flags):
            raise Blocked("invalid file mutation flag")
    return _one_root(roots)


def classify(command: str, *, stdin: bytes | None = None) -> tuple[str, str, str | None]:
    try:
        args = shlex.split(command)
    except ValueError as exc:
        raise Blocked("malformed OpenClaw remote command") from exc
    if len(args) == 2 and args[0] == "/bin/sh" and args[1].endswith("/exec.sh"):
        directory = exec_dir(args[1][:-8])
        return "exec-run", load_map(directory), directory
    if len(args) >= 4 and args[:2] == ["/bin/sh", "-c"]:
        script, label, rest = args[2], args[3], args[4:]
        if label == "openclaw-sandbox-check" and script == CHECK_SCRIPT and len(rest) == 1:
            return "check", runtime_root(rest[0]), None
        if label == "openclaw-sandbox-stage" and script == STAGE_SCRIPT and len(rest) == 2:
            root = stage_root(rest[1])
            if rest[0] != WORKSPACE_ROOT or posixpath.dirname(rest[1]) != WORKSPACE_ROOT:
                raise Blocked("bootstrap stage parent mismatch")
            return "stage", root, None
        if label == "openclaw-sandbox-upload" and len(rest) == 2:
            _sha(script, "upload")
            root = stage_root(rest[1]) if STAGE_RE.fullmatch(rest[1]) else runtime_root(rest[1])
            if not rest[0].startswith(rest[1] + "/") or _one_root([rest[0], rest[1]], allow_stage=True) != root:
                raise Blocked("upload target/root mismatch")
            return "upload", root, None
        if label == "openclaw-validate-workdir" and len(rest) == 2:
            _sha(script, "workdir")
            root = _one_root(rest)
            if rest[1] not in (root + "/workspace", root + "/agent"):
                raise Blocked("workdir validation root mismatch")
            return "workdir", root, None
        if label == "openclaw-sandbox-clear" and len(rest) == 2:
            _sha(script, "clear")
            root = _one_root(rest)
            if rest[1] != root or rest[0] != root + "/workspace/.openclaw/sandbox-skills":
                raise Blocked("skills clear path mismatch")
            return "clear", root, None
        if label == "openclaw-sandbox-fs" and rest:
            # Do not treat one in-scope pathname as authorization for arbitrary
            # shell. These are the complete scripts emitted by the pinned build.
            matches = [name for name in FS_SCRIPT_ARITY if digest(script.encode()) == SCRIPT_SHA[name]]
            if len(matches) != 1:
                raise Blocked("OpenClaw file-bridge shell script changed")
            name = matches[0]
            low, high = FS_SCRIPT_ARITY[name]
            if not low <= len(rest) <= high:
                raise Blocked("OpenClaw file-bridge argv shape changed")
            return "file", _fs_root(name, rest), None
        if label == "openclaw-sandbox-exec-stage" and script == EXEC_STAGE_SCRIPT and len(rest) == 1:
            directory = exec_dir(rest[0])
            if stdin is None:
                raise Blocked("exec stage requires inspected stdin")
            return "exec-stage", root_from_exec_script(stdin, directory), directory
        if label == "openclaw-sandbox-exec-cleanup" and script == EXEC_CLEANUP_SCRIPT and len(rest) == 1:
            directory = exec_dir(rest[0])
            return "exec-cleanup", load_map(directory), directory
        if label == "openclaw-sandbox-remove" and script == REMOVE_SCRIPT and len(rest) == 1:
            return "remove", runtime_root(rest[0]), None
    if len(args) == 5 and args[:2] == ["python3", "-c"]:
        script, stage, root = args[2:]
        _sha(script, "publish")
        if stage_root(stage) != runtime_root(root):
            raise Blocked("publish stage/root mismatch")
        return "publish", root, None
    if len(args) == 4 and args[:2] == ["python3", "-c"]:
        _sha(args[2], "stage-cleanup")
        return "stage-cleanup", stage_root(args[3]), None
    raise Blocked("unsupported OpenClaw SSH command shape")


def _map_file(directory: str) -> Path:
    return MAP_ROOT / (EXEC_RE.fullmatch(directory).group(1) + ".json")


def sweep_maps() -> dict:
    """Bounded opportunistic cleanup; never delete an unvalidated live map."""
    if not MAP_ROOT.exists():
        return {"checked": 0, "expired": 0}
    st = MAP_ROOT.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Blocked("unsafe exec continuation map directory")
    entries = list(MAP_ROOT.iterdir())
    if len(entries) > MAX_MAP_SWEEP_SCAN:
        raise Blocked("exec continuation map sweep scan bound exceeded")
    expired = 0
    now = time.time()
    for path in entries:
        if path.name == ".map.lock":
            _secure_file(path)
            continue
        if not re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\.json", path.name):
            raise Blocked("unexpected exec map entry")
        _secure_file(path)
        if now - path.lstat().st_mtime > MAP_TTL:
            path.unlink()
            expired += 1
    active = len([path for path in entries if path.name != ".map.lock"]) - expired
    if active > MAX_MAPS:
        raise Blocked("exec continuation map cap exceeded")
    return {"checked": len(entries), "expired": expired}


def load_map(directory: str) -> str:
    sweep_maps()
    path = _map_file(directory)
    if not path.exists():
        raise Blocked("unbound OpenClaw exec continuation")
    record = json.loads(_secure_file(path))
    root = runtime_root(record.get("runtime_root"))
    if record != {"schema": "clawgauge.openclaw-exec-map.v1", "remote_dir": directory,
                  "runtime_root": root, "cell": cell_id(root)}:
        raise Blocked("exec continuation map mismatch")
    if time.time() - path.lstat().st_mtime > MAP_TTL:
        raise Blocked("stale OpenClaw exec continuation")
    return root


def store_map(directory: str, root: str) -> None:
    if not MAP_ROOT.is_absolute() or MAP_ROOT.resolve(strict=False) != MAP_ROOT:
        raise Blocked("exec map path is not canonical and symlink-free")
    MAP_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = MAP_ROOT.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Blocked("unsafe exec continuation map directory")
    lock = MAP_ROOT / ".map.lock"
    lock_fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        _secure_file(lock)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        sweep_maps()
        if len(list(MAP_ROOT.glob("*.json"))) >= MAX_MAPS:
            raise Blocked("exec continuation map cap reached")
        data = json.dumps({"schema": "clawgauge.openclaw-exec-map.v1", "remote_dir": directory,
                           "runtime_root": root, "cell": cell_id(root)}, sort_keys=True).encode()
        fd = os.open(_map_file(directory), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        os.close(lock_fd)


def strict_ssh(tty: bool, remote_command: str) -> list[str]:
    args = ["-F", "/dev/null", "-p", "22", "-i", IDENTITY,
            "-tt" if tty else "-T"]
    for option in ("IdentitiesOnly=yes", f"UserKnownHostsFile={KNOWN_HOSTS}",
                   "StrictHostKeyChecking=yes", "UpdateHostKeys=no", "BatchMode=yes",
                   "ClearAllForwardings=yes", "ControlMaster=no", "LogLevel=ERROR",
                   "RequestTTY=force" if tty else "RequestTTY=no"):
        args += ["-o", option]
    return [str(REAL_SSH), *args, TARGET, remote_command]


def management(action: str, root: str) -> dict:
    remote = shlex.join(["/usr/bin/python3", "-I", REMOTE_HELPER, "openclaw-" + action,
                         "--parent", REMOTE_PARENT, "--runtime-root", root])
    proc = subprocess.run(strict_ssh(False, remote), input=b"", capture_output=True)
    if proc.returncode:
        raise Blocked(f"remote cell {action} failed ({proc.returncode}): {proc.stderr.decode(errors='replace')[-500:]}")
    try:
        return json.loads(proc.stdout)
    except (ValueError, UnicodeError) as exc:
        raise Blocked("remote cell lifecycle response invalid") from exc


def contained_argv(tty: bool, command: str, root: str) -> list[str]:
    base = strict_ssh(tty, command)[1:]
    return build_ssh_argv(base, cell_id(root))


def contained_upload_command(command: str) -> str:
    """macOS bsdtar writes host uid/gid; mapped user namespaces cannot chown them."""
    args = shlex.split(command)
    if len(args) != 6 or args[:2] != ["/bin/sh", "-c"] or args[3] != "openclaw-sandbox-upload":
        raise Blocked("not a pinned OpenClaw upload")
    _sha(args[2], "upload")
    original = 'tar -xf - -C "$1"'
    if not args[2].endswith(original):
        raise Blocked("upload script tail changed")
    args[2] = args[2][:-len(original)] + 'tar --no-same-owner --no-same-permissions -xf - -C "$1"'
    return shlex.join(args)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        sweep_maps()
        tty, command = parse_argv(argv)
        args = shlex.split(command)
        stage_stdin = None
        if len(args) >= 4 and args[:2] == ["/bin/sh", "-c"] and args[3] == "openclaw-sandbox-exec-stage":
            stage_stdin = sys.stdin.buffer.read(256 * 1024 + 1)
        kind, root, directory = classify(command, stdin=stage_stdin)
        if kind == "check":
            status = management("status", root)["status"]
            sys.stdout.write("1\n" if status == "ready" else "0\n")
            return 0
        if kind == "remove":
            management("destroy", root)
            return 0
        management("ensure", root)
        if kind == "upload":
            command = contained_upload_command(command)
        wrapped = contained_argv(tty, command, root)
        environment = dict(os.environ)
        environment.pop("CLAWGAUGE_CELL_ID", None)
        if kind == "exec-stage":
            store_map(directory, root)
            try:
                result = subprocess.run(wrapped, input=stage_stdin, env=environment)
            except BaseException:
                _map_file(directory).unlink(missing_ok=True)
                raise
            if result.returncode:
                _map_file(directory).unlink(missing_ok=True)
            return result.returncode
        if kind == "exec-cleanup":
            result = subprocess.run(wrapped, env=environment)
            if result.returncode == 0:
                _map_file(directory).unlink(missing_ok=True)
            return result.returncode
        os.execve(wrapped[0], wrapped, environment)
        raise AssertionError("execve returned")
    except (Blocked, OSError, ValueError, KeyError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 64


if __name__ == "__main__":
    raise SystemExit(main())
