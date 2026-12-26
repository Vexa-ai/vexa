"""Which uid and gids a child gets: its subject's for a workspace dispatch, else a uid of its own for as
long as it lives, and the host groups its profile names. What must be the same after a restart is kept
in a file only root writes.
"""
from __future__ import annotations

import fcntl
import grp
import json
import logging
import os
import pwd
import re
import secrets
import stat
import threading
from typing import Callable, Iterable, Mapping, Optional

from vexa_runtime.backends.process.errors import IsolationRefused
from vexa_runtime.backends.process.safe_fs import O_CLOEXEC


logger = logging.getLogger("vexa_runtime.backends.process.identity")
UID_BASE = 100000              # canonical numeric subject n → uid UID_BASE + n (and gid = uid)
GID_BASE = 200000              # per-shared-workspace gids, allocated sequentially from here

#: Numeric subjects at or past this map through the registry, so an arithmetic uid (which is also the
#: subject's primary gid) never reaches the shared-workspace gids.
NUMERIC_SUBJECT_LIMIT = GID_BASE - UID_BASE
SUBJECT_UID_BASE = 1_000_000_000   # every other subject: allocated once from here, persisted
SUBJECT_UID_LIMIT = 1_400_000_000
GID_LIMIT = SUBJECT_UID_BASE       # the shared-workspace gids never reach the subject range
WORKLOAD_UID_BASE = 1_500_000_000  # a workload with no subject: one uid per live workload
WORKLOAD_UID_SLOTS = 1_000_000

#: The highest uid a user namespace can name (2^32 - 2; 2^32 - 1 is the "no uid" sentinel).
MAX_NAMESPACE_UID = 4_294_967_294
GID_REGISTRY = ".vexa-shared-gids.json"   # root-owned 0600, at the store root
UID_REGISTRY = ".vexa-subject-uids.json"  # root-owned 0600, at the store root
MAX_SUBJECT_LEN = 256
_NUMERIC = re.compile(r"0|[1-9][0-9]{0,17}")                  # ASCII only: str.isdigit() is not
_SUBJECT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._@+=:-]*")      # one plain path component
_registry_lock = threading.Lock()


# ── subjects ──────────────────────────────────────────────────────────────────────────────────────

def numeric_uid(subject: str) -> Optional[int]:
    """The arithmetic uid of a canonical ASCII decimal subject below ``NUMERIC_SUBJECT_LIMIT``."""
    if _NUMERIC.fullmatch(subject) and int(subject) < NUMERIC_SUBJECT_LIMIT:
        return UID_BASE + int(subject)
    return None


def check_subject(subject: str) -> str:
    """The subject, or :class:`IsolationRefused` when it is not one plain name a uid can be kept for."""
    if not subject:
        raise IsolationRefused("the dispatch names no subject (VEXA_OWNER)")
    if len(subject) > MAX_SUBJECT_LEN or not _SUBJECT.fullmatch(subject):
        raise IsolationRefused("the subject is not a plain name (letters, digits and . _ @ + = : -)")
    return subject


def _read_registry(dir_fd: int, name: str, owner: int, base: int, limit: int) -> dict[str, int]:
    """A registry at the store root: a regular file root (``owner``) wrote — exactly one link, no
    access for group or others — holding plain-name keys and ids inside ``[base, limit)``. Anything
    else refuses: the registry decides uids and gids, so a file that does not look like root's own
    is not trusted."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | O_CLOEXEC, dir_fd=dir_fd)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise IsolationRefused(f"registry {name} cannot be read safely ({e.strerror})") from e
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        st = os.fstat(f.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != owner or st.st_nlink != 1
                or stat.S_IMODE(st.st_mode) & 0o077):
            raise IsolationRefused(f"registry {name} is not a private file of the store's owner")
        try:
            data = json.load(f)
        except ValueError as e:
            raise IsolationRefused(f"registry {name} is not JSON") from e
    if not isinstance(data, dict):
        raise IsolationRefused(f"registry {name} is not a JSON object")
    out: dict[str, int] = {}
    for key, value in data.items():
        if (not isinstance(key, str) or not _SUBJECT.fullmatch(key) or len(key) > MAX_SUBJECT_LEN
                or type(value) is not int or not base <= value < limit):
            raise IsolationRefused(f"registry {name} holds an entry outside its range")
        out[key] = value
    if len(set(out.values())) != len(out):
        raise IsolationRefused(f"registry {name} gives one id to two names")
    return out


def _replace_json_at(dir_fd: int, name: str, data: dict) -> None:
    tmp = f"{name}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | O_CLOEXEC, 0o600,
                 dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fchmod(f.fileno(), 0o600)
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def allocate(root_fd: int, registry: str, key: str, base: int, limit: int, *, owner: int = 0) -> int:
    """The id ``key`` holds in ``registry`` — allocated once (next after the highest), persisted."""
    with _registry_lock:
        fcntl.flock(root_fd, fcntl.LOCK_EX)
        try:
            reg = _read_registry(root_fd, registry, owner, base, limit)
            if key in reg:
                return reg[key]
            value = max(reg.values(), default=base - 1) + 1
            if value >= limit:
                raise IsolationRefused(f"{registry} is full")
            reg[key] = value
            _replace_json_at(root_fd, registry, reg)
            return value
        finally:
            fcntl.flock(root_fd, fcntl.LOCK_UN)


# ── per-workload uids (workloads that name no subject) ────────────────────────────────────────────

def uids_in_use(proc: str = "/proc") -> set[int]:
    """Every real/effective/saved uid a live process holds (empty where there is no /proc)."""
    out: set[int] = set()
    try:
        entries = os.listdir(proc)
    except OSError:
        return out
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(os.path.join(proc, entry, "status"), "rb") as f:
                for line in f:
                    if line.startswith(b"Uid:"):
                        out.update(int(v) for v in line.split()[1:4])
                        break
        except (OSError, ValueError):
            continue
    return out


def workload_uid_range(env: Optional[Mapping[str, str]] = None) -> tuple[int, int]:
    """The ``(base, slots)`` a workload with no subject takes its uid from: ``RUNTIME_WORKLOAD_UID_BASE`` and
    ``RUNTIME_WORKLOAD_UID_SLOTS`` (config.v1), else ``WORKLOAD_UID_BASE`` and ``WORKLOAD_UID_SLOTS``.

    The default range sits above 1.5e9, which a full 32-bit user namespace maps. A runtime inside a smaller
    namespace (a rootless container: 65,536 ids) cannot switch to a uid it does not map, and every spawn there
    fails with EINVAL; the operator names a range inside the mapped one instead (for example 40000 and 20000).
    A value that is not a whole number, a base under 1000 (the system's own users), no slots, or a range past
    the highest uid a namespace can name is refused at start, never clamped. So is a range that meets the ids
    given to subjects and shared workspaces, or an account of this host: a workload runs with its uid as its
    gid too, so a meeting bot there could open a person's or a team's files."""
    env = os.environ if env is None else env
    def whole(name: str, default: int) -> int:
        raw = (env.get(name) or "").strip()
        if not raw:
            return default
        if not (raw.isascii() and raw.isdigit()):
            raise ValueError(f"{name} must be a whole number")
        return int(raw)
    base = whole("RUNTIME_WORKLOAD_UID_BASE", WORKLOAD_UID_BASE)
    slots = whole("RUNTIME_WORKLOAD_UID_SLOTS", WORKLOAD_UID_SLOTS)
    if base < 1000:
        raise ValueError("RUNTIME_WORKLOAD_UID_BASE must be at least 1000 (below it are the system's own users)")
    if slots < 1:
        raise ValueError("RUNTIME_WORKLOAD_UID_SLOTS must be at least 1")
    if base + slots - 1 > MAX_NAMESPACE_UID:
        raise ValueError("RUNTIME_WORKLOAD_UID_BASE + RUNTIME_WORKLOAD_UID_SLOTS reaches past the highest uid")
    end = base + slots
    if base < SUBJECT_UID_LIMIT and end > UID_BASE:
        raise ValueError(f"the workload uid range {base}-{end - 1} meets the ids of subjects and shared "
                         f"workspaces ({UID_BASE}-{SUBJECT_UID_LIMIT - 1}); name one below or above them")
    if (base, slots) != (WORKLOAD_UID_BASE, WORKLOAD_UID_SLOTS):
        taken = sorted({n for p in pwd.getpwall() for n in (p.pw_uid, p.pw_gid) if base <= n < end}
                       | {g.gr_gid for g in grp.getgrall() if base <= g.gr_gid < end})
        if taken:
            raise ValueError(f"the workload uid range {base}-{end - 1} holds an account or group of this "
                             f"host: {taken[0]}")
    return base, slots


class WorkloadUids:
    """Hands each live workload with no subject a uid of its own from ``WORKLOAD_UID_BASE``: never one
    another live workload holds, never one any live process still runs as (a child the runtime lost
    track of across a restart keeps its uid to itself)."""

    def __init__(self, base: Optional[int] = None, slots: Optional[int] = None,
                 live_uids: Callable[[], set[int]] = uids_in_use) -> None:
        if base is None or slots is None:
            env_base, env_slots = workload_uid_range()
            base = env_base if base is None else base
            slots = env_slots if slots is None else slots
        self._base, self._slots, self._live_uids = base, slots, live_uids
        self._held: dict[str, int] = {}
        self._lock = threading.Lock()

    def acquire(self, workload_id: str) -> int:
        with self._lock:
            if workload_id in self._held:
                return self._held[workload_id]
            busy = set(self._held.values()) | self._live_uids()
            for uid in range(self._base, self._base + self._slots):
                if uid not in busy:
                    self._held[workload_id] = uid
                    return uid
        raise IsolationRefused("no free workload uid")

    def release(self, workload_id: str) -> None:
        with self._lock:
            self._held.pop(workload_id, None)


def group_ids(names: Iterable[str]) -> tuple[int, ...]:
    """The gids of the host groups a profile names; a name the host lacks is skipped (logged)."""
    out: list[int] = []
    for name in names:
        try:
            out.append(grp.getgrnam(name).gr_gid)
        except KeyError:
            logger.info("host group %r does not exist here; not joined", name)
    return tuple(g for g in out if g != 0)
