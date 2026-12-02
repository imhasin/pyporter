"""Filesystem helpers with path-traversal and symlink protections."""

from __future__ import annotations

import os
import stat
import tempfile
from typing import Iterator, List, Optional, Tuple

SKIP_DIRS = {".git", ".hg", ".svn", "__pycache__", ".tox", ".nox", ".venv", "venv", "node_modules", ".mypy_cache", ".pytest_cache"}
PY_SUFFIXES = (".py", ".pyw")


class UnsafePathError(ValueError):
    pass


def is_within(path: str, root: str) -> bool:
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # different drives on Windows
        return False


def read_regular_file(path: str, max_bytes: int, nofollow: bool = False) -> bytes:
    """Read a regular file (not a FIFO/device), refusing anything above ``max_bytes``.

    ``nofollow`` refuses a final-component symlink at open time. Directory walks use it so
    a file swapped for a symlink between the walk's lstat() and the read can't pull in
    something outside the tree (e.g. ~/.ssh/id_rsa copied into the output by --copy-other).
    """
    flags = os.O_RDONLY | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_NONBLOCK", 0)
    if nofollow:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise UnsafePathError(f"{path}: not a regular file")
        if st.st_size > max_bytes:
            raise UnsafePathError(f"{path}: {st.st_size} bytes exceeds the {max_bytes}-byte limit (--max-bytes)")
        chunks: List[bytes] = []
        remaining = max_bytes + 1
        while remaining > 0:
            chunk = os.read(fd, min(1 << 20, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > max_bytes:
            raise UnsafePathError(f"{path}: grew beyond the {max_bytes}-byte limit while reading")
        return data
    finally:
        os.close(fd)


def iter_python_files(root: str, exclude_dirs: Tuple[str, ...] = (), copy_other: bool = False) -> Iterator[Tuple[str, str, bool]]:
    """Yield (absolute_path, relative_path, is_python) for regular files under ``root``.

    Symlinks (to files or directories) are never followed.
    """
    root_real = os.path.realpath(root)
    excluded = [os.path.realpath(d) for d in exclude_dirs]
    for dirpath, dirnames, filenames in os.walk(root_real, followlinks=False):
        keep = []
        for d in sorted(dirnames):
            full = os.path.join(dirpath, d)
            if d in SKIP_DIRS or os.path.islink(full):
                continue
            if any(is_within(full, e) for e in excluded):
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            full = os.path.join(dirpath, f)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue  # symlinks, FIFOs, sockets, devices
            rel = os.path.relpath(full, root_real)
            is_py = f.endswith(PY_SUFFIXES)
            if is_py or copy_other:
                yield full, rel, is_py


def safe_join(root: str, rel: str) -> str:
    """Join ``rel`` under ``root``; refuse absolute paths and any ``..`` escape."""
    if os.path.isabs(rel) or rel.startswith(("/", "\\")):
        raise UnsafePathError(f"refusing absolute path {rel!r}")
    parts = rel.replace("\\", "/").split("/")
    if any(p == ".." for p in parts):
        raise UnsafePathError(f"refusing path with '..': {rel!r}")
    dest = os.path.normpath(os.path.join(root, rel))
    if not is_within(os.path.dirname(dest) or root, root) and os.path.exists(os.path.dirname(dest)):
        raise UnsafePathError(f"{rel!r} resolves outside the output directory")
    root_abs = os.path.abspath(root)
    if os.path.commonpath([os.path.abspath(dest), root_abs]) != root_abs:
        raise UnsafePathError(f"{rel!r} resolves outside the output directory")
    return dest


def write_atomic(dest: str, data: bytes, mode: int = 0o644, force: bool = False, root: Optional[str] = None) -> None:
    """Write ``data`` to ``dest`` atomically. Never follows a symlink at ``dest`` and (when
    ``root`` is given) re-checks after creating directories that the parent is inside root."""
    parent = os.path.dirname(os.path.abspath(dest)) or "."
    if root is not None:
        # Check the deepest *existing* ancestor before creating anything, so a pre-planted
        # symlink inside the output tree cannot make us create directories elsewhere.
        probe = parent
        while not os.path.lexists(probe):
            up = os.path.dirname(probe)
            if up == probe:
                break
            probe = up
        root_abs = os.path.abspath(root)
        creating_root = os.path.commonpath([os.path.abspath(probe), root_abs]) == os.path.abspath(probe)
        if not (is_within(probe, root) or creating_root):
            raise UnsafePathError(f"{dest}: resolves outside {root}")
    os.makedirs(parent, exist_ok=True)
    if root is not None and not is_within(parent, root):
        raise UnsafePathError(f"{dest}: parent directory resolves outside {root}")
    if os.path.islink(dest):
        raise UnsafePathError(f"{dest}: refusing to replace a symlink")
    if os.path.exists(dest) and not force:
        raise FileExistsError(f"{dest} already exists (use --force to overwrite)")
    if os.path.exists(dest) and not os.path.isfile(dest):
        raise UnsafePathError(f"{dest}: exists and is not a regular file")
    fd, tmp = tempfile.mkstemp(prefix=".pyporter-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, mode & ~umask)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def output_mode_for(src: str) -> int:
    """Permission bits for an output: the input's own bits (never wider), so a private
    0600 script does not turn into a world-readable port."""
    try:
        st = os.stat(src)
    except OSError:
        return 0o600
    return stat.S_IMODE(st.st_mode) & 0o777
