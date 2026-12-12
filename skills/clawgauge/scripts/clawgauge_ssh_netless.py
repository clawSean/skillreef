#!/usr/bin/env python3
"""SSH shim that puts every remote sandbox command in a network namespace.

This is an opt-in artifact for the sandbox SSH command setting. It is not
active merely by existing. OpenClaw passes the normal SSH argv after the
configured command path; the final argv entry is the remote command.
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path


REAL_SSH = Path("/usr/bin/ssh")
REMOTE_PREFIX = "exec /usr/bin/unshare -Un --map-current-user -- /bin/sh -c "


class WrapperError(ValueError):
    """Raised when an invocation is not the supported OpenClaw SSH shape."""


def build_ssh_argv(argv: list[str]) -> list[str]:
    if not REAL_SSH.is_file():
        raise WrapperError(f"real SSH client is missing: {REAL_SSH}")
    if len(argv) < 6:
        raise WrapperError("expected OpenClaw SSH options, host, and remote command")
    if "-F" not in argv:
        raise WrapperError("missing isolated SSH config (-F)")
    if not ({"-T", "-tt"} & set(argv)):
        raise WrapperError("missing explicit TTY policy")
    remote_command = argv[-1]
    if not remote_command or remote_command.startswith("-"):
        raise WrapperError("missing remote command")
    wrapped = REMOTE_PREFIX + shlex.quote(remote_command)
    return [str(REAL_SSH), *argv[:-1], wrapped]


def main() -> int:
    try:
        command = build_ssh_argv(sys.argv[1:])
    except WrapperError as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 64
    os.execv(command[0], command)
    raise AssertionError("os.execv returned")


if __name__ == "__main__":
    raise SystemExit(main())
