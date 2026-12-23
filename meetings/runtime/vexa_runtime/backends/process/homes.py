"""A fresh private HOME for each child, removed when the child has ended."""
from __future__ import annotations

import logging
import os
import secrets
import shutil
import stat
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from vexa_runtime.backends.process.errors import IsolationRefused
from vexa_runtime.backends.process.ids import uids_in_use
from vexa_runtime.backends.process.safe_fs import DIR_FLAGS, O_CLOEXEC, close, open_trusted_dir


logger = logging.getLogger("vexa_runtime.backends.process.identity")

#: Where the children's private HOMEs are made (root-owned 0711; each HOME 0700, one per child).
HOMES_ROOT = "/var/lib/vexa-runtime/homes"


# ── private HOMEs ─────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class StagedFile:
    """A file copied into a child's fresh HOME: ``source`` (read by the runtime) lands at
    ``home_path`` (relative to the HOME), owned by the child, mode 0400."""

    source: str
    home_path: str


def _home_parts(home_path: str) -> list[str]:
    parts = [p for p in home_path.split("/") if p]
    if not parts or home_path.startswith("/") or any(p in (".", "..") for p in parts):
        raise IsolationRefused(f"staged file path {home_path!r} is not relative to the HOME")
    return parts


def make_home(uid: int, gid: int, *, homes_root: str = HOMES_ROOT, owner: int = 0,
              staged: Iterable[StagedFile] = ()) -> tuple[str, str]:
    """A FRESH private HOME for one child, and the TMPDIR inside it: made by root (``owner``) as a
    new 0700 directory in a root-owned 0711 parent, filled (``tmp/``, the staged files) while only
    root can reach it, then handed to ``uid``/``gid`` innermost first. Nothing a child wrote before
    is reused. Returns ``(home, tmp)``."""
    parent = open_trusted_dir(homes_root, owner=owner, create_mode=0o711)
    created: list[int] = []
    home_fd = None
    try:
        if stat.S_IMODE(os.fstat(parent).st_mode) != 0o711:
            os.fchmod(parent, 0o711)
        for _ in range(8):
            name = f"{uid}.{secrets.token_hex(8)}"
            try:
                os.mkdir(name, 0o700, dir_fd=parent)
                break
            except FileExistsError:
                continue
        else:
            raise IsolationRefused("could not make a fresh HOME")
        home_fd = os.open(name, DIR_FLAGS, dir_fd=parent)
        os.mkdir("tmp", 0o700, dir_fd=home_fd)
        created.append(os.open("tmp", DIR_FLAGS, dir_fd=home_fd))
        for item in staged:
            parts = _home_parts(item.home_path)
            try:
                with open(item.source, "rb") as f:
                    data = f.read()
            except OSError as e:
                logger.warning("credential file %s not staged (%s)", item.source, e.strerror)
                continue
            dfd = os.dup(home_fd)
            for d in parts[:-1]:
                try:
                    os.mkdir(d, 0o700, dir_fd=dfd)
                except FileExistsError:
                    pass
                nfd = os.open(d, DIR_FLAGS, dir_fd=dfd)
                close(dfd)
                dfd = nfd
                created.append(os.dup(dfd))
            try:
                ffd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | O_CLOEXEC,
                              0o400, dir_fd=dfd)
            finally:
                close(dfd)
            with os.fdopen(ffd, "wb") as out:
                out.write(data)
                os.fchmod(out.fileno(), 0o400)
                os.fchown(out.fileno(), uid, gid)
        for fd in reversed(created):                  # innermost first, the HOME itself last
            os.fchown(fd, uid, gid)
        os.fchown(home_fd, uid, gid)
        home = os.path.join(os.path.normpath(homes_root), name)
        return home, os.path.join(home, "tmp")
    finally:
        for fd in created:
            close(fd)
        close(home_fd)
        close(parent)


def sweep_homes(*, homes_root: str = HOMES_ROOT, owner: int = 0,
                live_uids: Optional[Callable[[], set[int]]] = None) -> int:
    """Remove the HOMEs whose uid no live process holds (left by a runtime that stopped before its
    children's teardown). Returns how many were removed."""
    real = os.path.normpath(homes_root)
    try:
        names = os.listdir(real)
    except OSError:
        return 0
    live = (live_uids or uids_in_use)()
    removed = 0
    for name in names:
        uid, _, rest = name.partition(".")
        if not uid.isascii() or not uid.isdigit() or not rest or int(uid) in live:
            continue
        remove_home(os.path.join(real, name), homes_root=homes_root, owner=owner)
        removed += 1
    return removed


def remove_home(home: str, *, homes_root: str = HOMES_ROOT, owner: int = 0) -> None:
    """Remove a HOME :func:`make_home` made (fd-based, never through a link). Best-effort."""
    if os.path.dirname(home) != os.path.normpath(homes_root):
        logger.warning("not removing %s: not a HOME this runtime made", home)
        return
    try:
        parent = open_trusted_dir(homes_root, owner=owner)
    except (OSError, IsolationRefused):
        return
    try:
        shutil.rmtree(os.path.basename(home), dir_fd=parent)
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning("could not remove HOME %s: %s", home, e.strerror)
    finally:
        close(parent)
