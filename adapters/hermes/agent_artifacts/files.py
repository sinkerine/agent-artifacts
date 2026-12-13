"""Symlink-safe file capture and atomic non-clobber restore."""

from __future__ import annotations

import base64
import errno
import os
import posixpath
import shutil
import stat
import subprocess
import uuid
from typing import Any, Mapping


class FileOperationError(RuntimeError):
    """Raised when file capture or restore violates safety or limit constraints."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def source_path(path: str, allow_reserved: bool = False) -> str:
    if (
        not path
        or path.startswith("/")
        or "\\" in path
        or "\0" in path
        or any(part in ("", ".", "..") for part in path.split("/"))
    ):
        raise FileOperationError("INVALID_PATH", "Use ordinary relative source paths without dot segments.")
    if not allow_reserved and (path == "manifest.json" or path.startswith(".agent-artifacts-")):
        raise FileOperationError("INVALID_PATH", "Reserved publication path.")
    return path


def reject_symlinks(path: str) -> None:
    absolute = os.path.abspath(path)
    parts = [p for p in absolute.split(os.sep) if p]
    current = os.sep
    for piece in parts:
        current = os.path.join(current, piece)
        st = os.lstat(current)
        if stat.S_ISLNK(st.st_mode):
            raise FileOperationError("SYMLINK", "Symlinks are not supported; name ordinary source files.")


def _reject_existing_ancestor_symlinks(path: str) -> None:
    absolute = os.path.abspath(path)
    parts = [p for p in absolute.split(os.sep) if p]
    current = os.sep
    for piece in parts:
        current = os.path.join(current, piece)
        try:
            st = os.lstat(current)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                break
            raise
        if stat.S_ISLNK(st.st_mode):
            raise FileOperationError("SYMLINK", "Symlinks are not supported; name ordinary source files.")


def capture(input_data: Mapping[str, Any], cwd: str, limits: Mapping[str, int]) -> dict[str, Any]:
    raw_files = input_data.get("files") or []
    if len(raw_files) > limits["maxFiles"]:
        raise FileOperationError("LIMIT", "Too many files; reduce the explicit file list.")

    entry = os.path.abspath(os.path.join(cwd, str(input_data["entrypoint"])))
    root = os.path.dirname(entry)
    seen: set[str] = set()
    total = 0
    captured: list[dict[str, str]] = []
    o_nofollow = getattr(os, "O_NOFOLLOW", 0)

    for name in raw_files:
        path = os.path.abspath(os.path.join(cwd, str(name)))
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        source_path(rel)
        if rel in seen:
            raise FileOperationError("DUPLICATE", "Duplicate normalized source path.")
        seen.add(rel)
        try:
            reject_symlinks(path)
            lst = os.lstat(path)
            if not stat.S_ISREG(lst.st_mode):
                raise FileOperationError("FILE", "Only ordinary source files may be published.")
            fd = os.open(path, os.O_RDONLY | o_nofollow | getattr(os, "O_NONBLOCK", 0))
        except FileOperationError:
            raise
        except OSError as exc:
            raise FileOperationError(
                "FILE",
                f"Cannot read {rel}; check existence, permissions and symlinks.",
            ) from exc

        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise FileOperationError("FILE", "Only ordinary source files may be published.")
            if st.st_size > limits["maxFileBytes"]:
                raise FileOperationError("LIMIT", f"File too large: {rel}")

            max_read = min(limits["maxFileBytes"], limits["maxTotalBytes"] - total) + 1
            chunks: list[bytes] = []
            read_total = 0
            while read_total < max_read:
                chunk = os.read(fd, max_read - read_total)
                if not chunk:
                    break
                chunks.append(chunk)
                read_total += len(chunk)
            data = b"".join(chunks)
            total += len(data)
            if len(data) > limits["maxFileBytes"] or total > limits["maxTotalBytes"]:
                raise FileOperationError("LIMIT", "Publication exceeds byte limits.")
            captured.append({"path": rel, "base64": base64.b64encode(data).decode("ascii")})
        finally:
            os.close(fd)

    entrypoint = posixpath.normpath(os.path.relpath(entry, root).replace(os.sep, "/"))
    if entrypoint not in seen:
        raise FileOperationError("ENTRYPOINT", "Include the entrypoint in files.")
    return {"entrypoint": entrypoint, "files": captured}


def restore(destination: str, files: list[tuple[str, bytes]], cwd: str | None = None) -> str:
    dest = os.path.abspath(os.path.join(cwd, destination) if cwd and not os.path.isabs(destination) else destination)
    parent = os.path.dirname(dest)
    _reject_existing_ancestor_symlinks(parent)
    if not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    reject_symlinks(parent)

    try:
        os.lstat(dest)
        raise FileOperationError("RESTORE_EXISTS", "Restore destination must not exist.")
    except OSError as exc:
        if exc.errno != errno.ENOENT:
            raise

    temp = os.path.join(parent, f".agent-artifacts-restore-{uuid.uuid4()}")
    try:
        os.mkdir(temp)
        for rel_path, data in files:
            safe_rel = source_path(rel_path)
            target = os.path.join(temp, safe_rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                view = memoryview(data)
                written = 0
                while written < len(data):
                    written += os.write(fd, view[written:])
                os.fsync(fd)
            finally:
                os.close(fd)

        mv_bin = os.environ.get("AGENT_ARTIFACTS_MV", "mv")
        proc = subprocess.run(
            [mv_bin, "--no-clobber", "--no-target-directory", temp, dest],
            capture_output=True,
            text=True,
            check=False,
        )
        if os.path.exists(temp) or proc.returncode != 0:
            if os.path.lexists(dest):
                raise FileOperationError("RESTORE_EXISTS", "Restore destination must not exist.")
            raise FileOperationError(
                "RESTORE",
                "Restore failed; check destination permissions and filesystem.",
            )
    finally:
        shutil.rmtree(temp, ignore_errors=True)

    return dest
