"""Root's filesystem work that never follows a link: directories are opened by descriptor with
O_NOFOLLOW.
"""
from __future__ import annotations

import errno
import logging
import os
import stat
from typing import Optional

from vexa_runtime.backends.process.errors import IsolationRefused


logger = logging.getLogger("vexa_runtime.backends.process.identity")
O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_PATH = getattr(os, "O_PATH", 0)
DIR_FLAGS = os.O_RDONLY | _O_DIRECTORY | os.O_NOFOLLOW | O_CLOEXEC

#: Opening a tree entry only to fstat and re-own it: O_PATH where the platform has it (no read, no
#: device side effects), else a non-blocking read open.
_LEAF_FLAGS = ((_O_PATH or (os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0)))
               | os.O_NOFOLLOW | O_CLOEXEC)


# ── safe filesystem primitives (root's view) ──────────────────────────────────────────────────────

def close(fd: Optional[int]) -> None:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def trusted_owner(st: os.stat_result, owner: int) -> bool:
    return st.st_uid in (0, owner)


def open_trusted_dir(path: str, *, owner: int = 0, create_mode: Optional[int] = None) -> int:
    """Open ``path`` as a directory only ``owner`` (or root) controls, walking the path AS GIVEN from
    ``/`` with ``O_NOFOLLOW``: every component must be a directory (a link anywhere refuses) owned by
    root or ``owner``, and none above the last may be writable by group or others unless sticky. A
    missing component is created (owned by whoever runs this) when ``create_mode`` is given. Returns
    an fd; :class:`IsolationRefused` on any component that fails."""
    if not path.startswith("/"):
        raise IsolationRefused(f"{path!r} is not an absolute path")
    real = os.path.normpath(path)
    parts = [p for p in real.split("/") if p]
    if ".." in parts:
        raise IsolationRefused(f"{path!r} names a parent directory")
    fd = os.open("/", DIR_FLAGS)
    try:
        for i, name in enumerate(parts):
            last = i == len(parts) - 1
            try:
                nfd = os.open(name, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if create_mode is None:
                    raise
                try:
                    os.mkdir(name, create_mode if last else 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
                nfd = os.open(name, DIR_FLAGS, dir_fd=fd)
            except OSError as e:
                raise IsolationRefused(f"{real}: component {name!r} is not a plain directory ({e.strerror})") from e
            close(fd)
            fd = nfd
            st = os.fstat(fd)
            if not trusted_owner(st, owner):
                raise IsolationRefused(f"{real}: component {name!r} is owned by uid {st.st_uid}")
            if not last and st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX:
                raise IsolationRefused(f"{real}: component {name!r} is writable by others")
        out, fd = fd, None
        return out
    finally:
        close(fd)


def open_dir_at(parent_fd: int, name: str) -> Optional[int]:
    """``name`` under ``parent_fd`` as a directory, never through a link. ``None`` when absent;
    :class:`IsolationRefused` when it is a link or not a directory."""
    try:
        return os.open(name, DIR_FLAGS, dir_fd=parent_fd)
    except FileNotFoundError:
        return None
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):
            raise IsolationRefused(f"{name!r} is a link or not a directory") from e
        raise


def open_rel_dir(root_fd: int, rel: str) -> Optional[int]:
    """Walk a store-relative path from the store root fd, every component without following a link.
    ``None`` when a component is absent."""
    parts = [p for p in rel.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise IsolationRefused(f"{rel!r} leaves the store")
    fd = os.dup(root_fd)
    try:
        for name in parts:
            nfd = open_dir_at(fd, name)
            close(fd)
            fd = nfd
            if fd is None:
                return None
        out, fd = fd, None
        return out
    finally:
        close(fd)


def _reown_leaf(name: str, dir_fd: int, uid: int, gid: int) -> None:
    """Re-own one non-directory entry: a regular file with exactly one link, never a link itself."""
    try:
        fd = os.open(name, _LEAF_FLAGS, dir_fd=dir_fd)
    except OSError:
        return                                        # vanished, a link (ELOOP), a FIFO with no peer
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (st.st_uid, st.st_gid) == (uid, gid):
            return
        if st.st_nlink != 1:
            logger.warning("not re-owning a hard-linked file in a tenant tree (%s)", name)
            return
        if _O_PATH:
            os.chown(f"/proc/self/fd/{fd}", uid, gid)   # the exact inode the fd names
        else:
            os.fchown(fd, uid, gid)
    except OSError as e:
        logger.warning("chown failed for %s: %s", name, e.strerror)
    finally:
        close(fd)


def chown_tree(top_fd: int, uid: int, gid: int) -> None:
    """Re-own the tree under ``top_fd`` without ever following a link: directories are re-owned
    through the fds an ``fwalk`` opens, files through an ``O_NOFOLLOW`` open of each entry. Links,
    special files and hard-linked files keep their owner."""
    os.fchown(top_fd, uid, gid)
    for _dirpath, _dirs, files, dfd in os.fwalk(".", dir_fd=top_fd, follow_symlinks=False):
        try:
            os.fchown(dfd, uid, gid)
        except OSError as e:
            logger.warning("chown failed for a directory: %s", e.strerror)
        for name in files:
            _reown_leaf(name, dfd, uid, gid)
