#!/usr/bin/env python3
"""Fail-closed, opt-in SSH command shim for a controller-bound ClawGauge cell.

OpenClaw passes normal ssh argv, ending in one remote command.  A trusted
controller must bind CLAWGAUGE_CELL_ID before any sandbox operation.  With no
binding this shim refuses to run; simply setting sandbox.ssh.command to this
file cannot accidentally create an uncontained workspace.
"""
from __future__ import annotations

import base64
import os
import re
import shlex
import sys
from pathlib import Path

REAL_SSH = Path("/usr/bin/ssh")
REMOTE_HELPER = "/work/crabbox/clawgauge-controller/clawgauge_containment_remote.py"
REMOTE_PARENT = "/work/crabbox/clawgauge-containment-cells"
TARGET = "crabbox@192.168.64.2"
IDENTITY = "~/Library/Application Support/crabbox/testboxes/cbx_981609ec9069/id_ed25519"
KNOWN_HOSTS = "~/projects/clawosseum/artifacts/containment/clawosseum-ssh.known_hosts"
CELL_RE = re.compile(r"[a-f0-9]{32}\Z")


class WrapperError(ValueError):
    pass


def _option(argv: list[str], option: str) -> list[str]:
    return [argv[i + 1] for i, item in enumerate(argv[:-1]) if item == option]


def build_ssh_argv(argv: list[str], cell: str | None) -> list[str]:
    if not REAL_SSH.is_file():
        raise WrapperError("system ssh unavailable")
    if not cell or not CELL_RE.fullmatch(cell):
        raise WrapperError("trusted controller cell binding absent/invalid")
    if len(argv) < 10 or argv[-2] != TARGET or not argv[-1] or argv[-1].startswith("-"):
        raise WrapperError("unexpected target or missing remote command")
    if _option(argv, "-F") != ["/dev/null"]:
        raise WrapperError("SSH config must be isolated")
    if _option(argv, "-p") != ["22"] or _option(argv, "-i") != [IDENTITY]:
        raise WrapperError("SSH endpoint/identity mismatch")
    tty_flags = [part for part in argv if part in ("-T", "-tt")]
    if len(tty_flags) != 1:
        raise WrapperError("explicit TTY policy required")
    # Do not forward arbitrary ssh options: ProxyCommand, forwarding and local
    # command hooks execute outside the remote namespace.
    options = []
    index = 0
    while index < len(argv) - 2:
        item = argv[index]
        if item in ("-T", "-tt"):
            index += 1
        elif item in ("-F", "-p", "-i", "-o") and index + 1 < len(argv) - 2:
            if item == "-o":
                options.append(argv[index + 1])
            index += 2
        else:
            raise WrapperError("unsupported SSH flag or malformed option")
    allowed_options = {"IdentitiesOnly=yes", f"UserKnownHostsFile={KNOWN_HOSTS}",
                       "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
                       "BatchMode=yes", "RequestTTY=no", "RequestTTY=force",
                       "ClearAllForwardings=yes", "ControlMaster=no",
                       "LogLevel=ERROR"}
    if any(option not in allowed_options for option in options):
        raise WrapperError("unapproved SSH option")
    option_names = [option.split("=", 1)[0] for option in options]
    if len(option_names) != len(set(option_names)):
        raise WrapperError("duplicate/conflicting SSH option")
    if ((tty_flags[0] == "-T" and "RequestTTY=force" in options)
            or (tty_flags[0] == "-tt" and "RequestTTY=no" in options)):
        raise WrapperError("conflicting SSH TTY policy")
    required = {"IdentitiesOnly=yes", f"UserKnownHostsFile={KNOWN_HOSTS}",
                "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
                "BatchMode=yes", "ClearAllForwardings=yes", "ControlMaster=no"}
    if not required.issubset(options):
        raise WrapperError("strict SSH host authentication missing")
    command = argv[-1]
    if "\x00" in command or len(command.encode("utf-8")) > 128 * 1024:
        raise WrapperError("remote command size/encoding blocked")
    encoded = base64.b64encode(command.encode()).decode()
    inner = shlex.join(["/usr/bin/python3", "-I", REMOTE_HELPER, "exec",
                        "--parent", REMOTE_PARENT, "--cell", cell,
                        "--command-b64", encoded])
    return [str(REAL_SSH), *argv[:-1], inner]


def main() -> int:
    try:
        command = build_ssh_argv(sys.argv[1:], os.environ.get("CLAWGAUGE_CELL_ID"))
    except WrapperError as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 64
    environment = dict(os.environ)
    environment.pop("CLAWGAUGE_CELL_ID", None)
    os.execve(command[0], command, environment)
    raise AssertionError("execv returned")


if __name__ == "__main__":
    raise SystemExit(main())
