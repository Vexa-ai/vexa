"""isolation.py — the POSIX identity of every child the PROCESS backend (the lite deployment) starts.

Docker/k8s workers get tenant isolation from the mount table (one bind per mount — see mounts.py):
another tenant's workspace simply isn't in the container. Lite workers are CHILD PROCESSES sharing one
filesystem, so the wall must be the kernel's instead.

Under a root runtime, NO child runs as root:

* a workload that names workspaces (an agent worker) runs as its SUBJECT's uid — private tiers are
  ``0700``-owned by that uid, and each shared workspace gets its OWN gid (allocated once, persisted in
  a root-owned registry at the store root) that member workers join as a supplementary group.
  ``_global`` stays root-owned world-readable — enforced read-only for everyone;
* a workload with no workspace (a meeting bot) runs as a uid of its OWN, unique among the live
  workloads, with only the supplementary groups its profile names;
* every child gets a FRESH private HOME (and TMPDIR inside it), made by root in a root-owned directory
  and handed over only once it is complete, so root never writes into a path a child could have
  prepared.

A subject maps to a uid deterministically: a canonical ASCII decimal below ``NUMERIC_SUBJECT_LIMIT``
is ``UID_BASE + n``; anything else (another spelling, a name) is allocated once from
``SUBJECT_UID_BASE`` and persisted in a root-owned registry at the store root. A subject that is
empty, too long or not a plain name is refused. When anything here cannot be done the spawn is
REFUSED (:class:`IsolationRefused`) — a root runtime never falls back to a root child.

Root does its filesystem work on directory file descriptors with ``O_NOFOLLOW``: the store root's
path is checked from ``/`` (every component root-owned, none writable by others unless sticky), the
tiers are opened without following links, a tenant's tree is re-owned by an fd walk that never
follows a link and leaves hard-linked files alone, and the registries are read and replaced without
following links.

A runtime that is not root cannot change uids: its children run as its own (non-root) uid, and a
workspace dispatch says loudly that the per-subject wall is unavailable.
"""
from __future__ import annotations

import errno
import logging
import os
import stat
from dataclasses import dataclass, field, replace
from typing import Callable, Mapping, Optional

from vexa_runtime.backends.process import userns
from vexa_runtime.backends.process.errors import IsolationRefused
from vexa_runtime.backends.process.ids import (
    GID_BASE,
    GID_LIMIT,
    GID_REGISTRY,
    SUBJECT_UID_BASE,
    SUBJECT_UID_LIMIT,
    UID_REGISTRY,
    allocate,
    check_subject,
    numeric_uid,
)
from vexa_runtime.backends.process.safe_fs import (
    chown_tree,
    close,
    open_dir_at,
    open_rel_dir,
    open_trusted_dir,
    trusted_owner,
)
from vexa_runtime.spec.mounts import mount_set


logger = logging.getLogger("vexa_runtime.backends.process.identity")


@dataclass(frozen=True)
class ProcessIsolation:
    """One workspace dispatch's plan: run as ``uid`` (gid = uid, + shared-workspace ``groups``);
    ``private`` dirs are owned ``uid`` mode 0700; ``shared`` dirs owned root:<gid> mode 2770.
    ``uid`` is ``None`` until :func:`apply_process_isolation` resolves a registry-mapped subject."""

    subject: str
    store_root: str
    uid: Optional[int] = None
    private: tuple[str, ...] = ()
    shared: tuple[tuple[str, str], ...] = ()   # (path, workspace slug/id) — gid resolved at apply
    groups: tuple[int, ...] = field(default=(), compare=False)  # filled by apply (registry-backed)

    @property
    def gid(self) -> Optional[int]:
        return self.uid


@dataclass(frozen=True)
class ChildIdentity:
    """Who one child runs as, and the private HOME made for it."""

    uid: int
    gid: int
    groups: tuple[int, ...]
    home: str
    tmp: str


def plan_process_isolation(env: Mapping[str, str], *, euid: Optional[int] = None) -> Optional[ProcessIsolation]:
    """Env → the plan for a workspace dispatch, or ``None`` for a workload that names no workspace.

    Under a root runtime a workspace dispatch whose plan cannot be made raises
    :class:`IsolationRefused`. A non-root runtime returns ``None`` with ONE loud warning."""
    if euid is None:
        euid = os.geteuid()
    mounts = mount_set(env)
    # The store root is the runtime's own (workload_env injects it); a dispatch cannot move it.
    root = env.get("VEXA_WORKSPACE_MOUNT_TARGET") or ""
    if not root and not mounts:
        return None                                   # a bot: no workspace, planned elsewhere
    if euid != 0:
        logger.warning("workspace isolation UNAVAILABLE for this dispatch (runtime is not root — "
                       "cannot setuid workers); the worker runs as the runtime's own uid. Run lite's "
                       "runtime as root.")
        return None
    if not root:
        raise IsolationRefused("the dispatch names workspaces but the runtime has no store root")
    subject = check_subject((env.get("VEXA_OWNER") or "").strip())
    private: list[str] = []
    shared: list[tuple[str, str]] = []
    for m in mounts:
        path, role = m.get("path") or "", m.get("role") or "private"
        if not path:
            continue
        if role in ("private", "system"):
            private.append(path)
        elif role == "shared":
            shared.append((path, str(m.get("slug") or os.path.basename(path.rstrip("/")))))
        # role == "global": root-owned world-readable — enforced ro by ownership, nothing to do
    return ProcessIsolation(subject=subject, store_root=root, uid=numeric_uid(subject),
                            private=tuple(private), shared=tuple(shared))


# ── apply (store-level effects) ───────────────────────────────────────────────────────────────────

_SPECIAL = {".attached", ".system", ".home", "_global", GID_REGISTRY, UID_REGISTRY}


def _sweep_default_deny(tier_fd: int) -> None:
    """DEFAULT-DENY for tenants that never dispatched since isolation shipped: every tenant dir in
    the tier whose mode is still open gets 0700 (owner unchanged — the owner's own next dispatch
    re-owns it). Top level only (0700 on the top seals the tree), opened without following links.
    Dirs already sealed (0700) or group-managed (2770 shared) are left alone."""
    for entry in os.scandir(tier_fd):
        if entry.name in _SPECIAL:
            continue
        try:
            fd = open_dir_at(tier_fd, entry.name)
        except IsolationRefused:
            continue                                  # a link or a file: not a tenant dir
        if fd is None:
            continue
        try:
            mode = stat.S_IMODE(os.fstat(fd).st_mode)
            if mode not in (0o700, 0o2770):
                os.fchmod(fd, 0o700)
        finally:
            close(fd)


def _tier(root_fd: int, name: str, owner: int) -> Optional[int]:
    """A store tier (``.attached``, ``.system``): root-owned, traversable, not listable (0711)."""
    fd = open_dir_at(root_fd, name)
    if fd is None:
        return None
    st = os.fstat(fd)
    if not trusted_owner(st, owner) or st.st_mode & 0o022:
        os.close(fd)
        raise IsolationRefused(f"store tier {name} is not the store owner's alone")
    if stat.S_IMODE(st.st_mode) != 0o711:
        os.fchmod(fd, 0o711)                          # tighten: traversable, not listable
    return fd


def apply_process_isolation(plan: ProcessIsolation, *, owner: int = 0) -> ProcessIsolation:
    """Materialize the plan on the store: traversal perms on the root and tiers, the DEFAULT-DENY
    sweep over every tenant dir, the subject's uid (registry-allocated when not numeric), private
    0700 trees, shared 2770 group trees. Idempotent and cheap when ownership already matches.
    ``owner`` is who the store's own directories belong to (root in production). Returns the plan
    with ``uid`` and the shared-workspace ``groups`` resolved; raises on anything it cannot do."""
    root = plan.store_root
    root_fd = open_trusted_dir(root, owner=owner)
    fds: list[Optional[int]] = []
    try:
        st = os.fstat(root_fd)
        if st.st_uid != owner:
            raise IsolationRefused(f"store root {root} is owned by uid {st.st_uid}")
        if st.st_mode & 0o022:
            # anything could have been planted while others could write here: refuse, and let the
            # deployment (Lite's entrypoint) set the store root right before the runtime starts
            raise IsolationRefused(f"store root {root} is writable by group or others")
        uid = plan.uid
        if uid is None:
            uid = allocate(root_fd, UID_REGISTRY, plan.subject, SUBJECT_UID_BASE, SUBJECT_UID_LIMIT,
                            owner=owner)
        tiers = {name: _tier(root_fd, name, owner) for name in (".attached", ".system")}
        fds.extend(tiers.values())
        # seal EVERY tenant dir, not just this dispatch's — a never-dispatched tenant's data must not
        # sit world-readable while it waits for its owner's first isolated dispatch
        for tier_fd in (root_fd, *(fd for fd in tiers.values() if fd is not None)):
            _sweep_default_deny(tier_fd)
        # the .attached/<subject> parent dir is the subject's too (their slots live under it)
        private = list(plan.private)
        if tiers[".attached"] is not None:
            private.append(os.path.join(root, ".attached", plan.subject))
        for path in private:
            fd = open_rel_dir(root_fd, os.path.relpath(path, root))
            if fd is None:
                continue
            try:
                st = os.fstat(fd)
                if st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700:
                    chown_tree(fd, uid, uid)
                    os.fchmod(fd, 0o700)
            finally:
                close(fd)
        groups: list[int] = []
        for path, ws_id in plan.shared:
            fd = open_rel_dir(root_fd, os.path.relpath(path, root))
            if fd is None:
                continue
            try:
                gid = allocate(root_fd, GID_REGISTRY, ws_id, GID_BASE, GID_LIMIT, owner=owner)
                groups.append(gid)
                st = os.fstat(fd)
                if st.st_gid != gid or stat.S_IMODE(st.st_mode) != 0o2770:
                    chown_tree(fd, owner, gid)
                    os.fchmod(fd, 0o2770)             # setgid: new files inherit the workspace group
            finally:
                close(fd)
        return replace(plan, uid=uid, groups=tuple(groups))
    finally:
        for fd in fds:
            close(fd)
        close(root_fd)


# ── the drop ──────────────────────────────────────────────────────────────────────────────────────

def _no_new_privs() -> Callable[[], None]:
    """``prctl(PR_SET_NO_NEW_PRIVS)`` for the forked child, resolved before the fork: no set-uid
    program can raise the child's privileges again. A host where it cannot be resolved refuses the
    spawn (:class:`IsolationRefused`) rather than starting a child without it."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        prctl = libc.prctl
    except (OSError, AttributeError) as e:
        raise IsolationRefused("prctl(PR_SET_NO_NEW_PRIVS) is not available here") from e

    def _set() -> None:
        if prctl(38, 1, 0, 0, 0) != 0:               # PR_SET_NO_NEW_PRIVS
            raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS failed")
    return _set


def preexec_for(identity: ChildIdentity, *, user_namespaces: bool = False) -> Callable[[], None]:
    """The Popen ``preexec_fn`` dropping the forked child to ``identity`` (groups → gid → uid, in that
    order — after setuid the process can no longer change groups), then proving the drop: a child
    that still holds uid 0 or gid 0 anywhere raises, and Popen fails the spawn. Unless its profile
    says it may (``user_namespaces``: a meeting bot, for Chromium's sandbox), the child then loses
    the ability to create a user namespace, for itself and all it starts (vexa_runtime.backends.process.userns); a
    machine without that filter refuses the spawn."""
    if identity.uid == 0 or identity.gid == 0:
        raise IsolationRefused("refusing to run a child as root")
    no_new_privs = _no_new_privs()
    refuse_userns: Optional[Callable[[], None]] = None
    if not user_namespaces:
        try:
            refuse_userns = userns.refusal()
        except OSError as e:
            raise IsolationRefused(f"cannot refuse the child user namespaces here ({e})") from e

    def _drop() -> None:
        os.setgroups(list(identity.groups))
        os.setgid(identity.gid)
        os.setuid(identity.uid)
        uids = os.getresuid() if hasattr(os, "getresuid") else (os.getuid(), os.geteuid())
        gids = os.getresgid() if hasattr(os, "getresgid") else (os.getgid(), os.getegid())
        if 0 in uids or 0 in gids or 0 in os.getgroups():
            raise OSError(errno.EPERM, "the child still holds root")
        no_new_privs()
        if refuse_userns is not None:
            refuse_userns()
    return _drop


def child_env_for(identity: ChildIdentity, env: Mapping[str, str]) -> dict[str, str]:
    """The child's env with its private HOME and the TMPDIR inside it (scratch files never collide
    across children in /tmp)."""
    return {**env, "HOME": identity.home, "TMPDIR": identity.tmp}
