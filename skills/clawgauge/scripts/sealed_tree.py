"""Local synthetic tree-path hygiene; not a same-UID isolation boundary."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path


def safe_relative(value: str) -> Path:
    if (not isinstance(value, str) or not value or "\\" in value or "\x00" in value
            or value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError(f"unsafe relative path: {value!r}")
    return Path(value)


def _real_directory(path: Path) -> Path:
    """Reject path aliases, including symlinked ancestors and traversal."""
    try:
        absolute = path.absolute()
        resolved = path.resolve(strict=True)
        mode = path.lstat().st_mode
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"unsafe directory: {path}") from exc
    if absolute != resolved or not stat.S_ISDIR(mode):
        raise ValueError(f"unsafe directory alias: {path}")
    return resolved


def sealed_file(root: Path, relative: str) -> Path:
    root_real = _real_directory(root)
    rel = safe_relative(relative)
    path = root / rel
    try:
        real = path.resolve(strict=True)
        metadata = path.lstat()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"unsafe file: {path}") from exc
    if (real != path.absolute() or not real.is_relative_to(root_real)
            or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1):
        raise ValueError(f"unsafe file alias or hardlink: {path}")
    return path


def tree_manifest(root: Path) -> dict[str, str]:
    root_real = _real_directory(root)
    found: dict[str, str] = {}
    inodes: set[tuple[int, int]] = set()
    for path in sorted(root.rglob("*")):
        try:
            real = path.resolve(strict=True)
            metadata = path.lstat()
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"unsafe tree entry: {path}") from exc
        if real != path.absolute() or not real.is_relative_to(root_real):
            raise ValueError(f"unsafe tree alias or escape: {path}")
        rel = path.relative_to(root).as_posix()
        safe_relative(rel)
        if stat.S_ISDIR(metadata.st_mode):
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError(f"unsafe tree entry or hardlink: {path}")
        inode = (metadata.st_dev, metadata.st_ino)
        if inode in inodes or rel in found:
            raise ValueError(f"duplicate tree alias: {path}")
        inodes.add(inode)
        found[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found
