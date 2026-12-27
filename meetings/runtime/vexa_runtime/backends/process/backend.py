"""ProcessBackend: a workload as a child process, for a single host without containers.

Output capture: each workload's stdout+stderr goes to a per-workload log file under
``PROCESS_LOG_DIR`` (default ``<tempdir>/vexa-workloads``; a root runtime ``/var/lib/vexa-runtime/logs``)
— the process analog of ``docker logs``.
A workload that exits nonzero gets its log tail surfaced at ERROR level through the runtime's own
logs the first time the exit is observed, so a crashed worker (e.g. an ImportError at startup) is
diagnosable from the runtime service logs instead of vanishing into /dev/null.

Group-scoped teardown: each workload is spawned as its own process-group leader
(``start_new_session=True`` → leader pid == pgid). Every path that ends a workload — an observed
self-exit, ``kill``/``cleanup``, and the Runtime's stop sequence — signals the whole *group*
(``os.killpg``), so a workload's children (e.g. the bot's Chromium tree) are reaped with it instead
of being reparented to PID 1 and stranded on the shared host. Declared limitation: descendants that
detach into their OWN process group (the join module's debug-view x11vnc/websockify, spawned
``detached: true``) are out of any group signal's reach — a container/host restart still clears
those.

A restart of the runtime alone leaves its children running. Each child's record (``records``) lets the
new process find, watch and end them; their exit codes cannot be read, so their end reads as failed."""
from __future__ import annotations

import logging
import os
import signal
import subprocess
from typing import Optional

from vexa_runtime.backends.process import output, records
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.backends.process.homes import HOMES_ROOT, StagedFile, make_home, remove_home, sweep_homes
from vexa_runtime.backends.process.identity import (
    ChildIdentity,
    apply_process_isolation,
    child_env_for,
    plan_process_isolation,
    preexec_for,
)
from vexa_runtime.backends.process.errors import IsolationRefused
from vexa_runtime.backends.process.ids import WorkloadUids, group_ids
from vexa_runtime.spec.shapes import Resources
from vexa_runtime.spec.mounts import mount_set
from vexa_runtime.profiles.runnable import Runnable, hands_subscription
from vexa_runtime.spec.env import child_environment

log = logging.getLogger("vexa_runtime.process")


def _signal_group(pgid: int, sig: int) -> bool:
    """Signal a whole process group by its pgid, which for our workloads equals the leader pid
    (spawned ``start_new_session=True``, so the leader IS the group leader — pid == pgid, and stays
    the pgid even after the leader dies, as long as any group member lives). Returns True if the
    signal was delivered, False if the group is already gone (``ProcessLookupError`` = the common,
    well-behaved case: every member already exited — nothing to reap). A non-root runtime that
    cannot reach a per-subject-uid group degrades LOUDLY (the module's stated convention) and never
    crashes the caller."""
    try:
        os.killpg(pgid, sig)
        return True
    except ProcessLookupError:
        return False
    except PermissionError as e:
        log.error("workload group %d: cannot signal (%s) — orphans may survive (non-root runtime?)",
                  pgid, e)
        return False


class ProcessBackend:
    name = "process"

    def __init__(self, *, homes_root: str = HOMES_ROOT, uids: Optional[WorkloadUids] = None) -> None:
        # Per-workload capture state: workloadId → (log path | None, failure already reported?).
        # Process-local, like the Runtime's handle map — absent after a restart, which is fine:
        # exit codes are unobservable without a live handle anyway.
        self._capture: dict[str, dict] = {}
        # The children this process started, until they are cleaned up (workloadId → process).
        self._children: dict[str, subprocess.Popen] = {}
        self._homes_root = homes_root
        self._uids = uids or WorkloadUids()
        if os.geteuid() == 0:
            removed = sweep_homes(homes_root=homes_root)
            if removed:
                log.info("removed %d HOME(s) left by children that are gone", removed)

    def _identity(self, workload_id: str, runnable: Runnable, env: dict[str, str]) -> ChildIdentity:
        """Who the child runs as under a ROOT runtime — never root. A workspace dispatch runs as its
        subject's uid on its isolated store; any other workload as a uid of its own with only the
        groups its profile names. Every child gets a fresh private HOME holding the profile's
        credential files. Raises when any of it cannot be done: the spawn is refused, never
        degraded to a root child."""
        plan = plan_process_isolation(env, euid=0)
        if plan is not None:
            plan = apply_process_isolation(plan)
            uid, groups = plan.uid, plan.groups
        else:
            uid, groups = self._uids.acquire(workload_id), group_ids(runnable.process_groups)
        staged = [StagedFile(source=c.source, home_path=c.home_path)
                  for c in runnable.credential_files if c.home_path] if hands_subscription(runnable, env) else []
        home, tmp = make_home(uid, uid, homes_root=self._homes_root, staged=staged)
        return ChildIdentity(uid=uid, gid=uid, groups=tuple(groups), home=home, tmp=tmp)

    def start(
        self,
        workload_id: str,
        runnable: Runnable,
        env: dict[str, str],
        resources: Optional[Resources] = None,
        avoid_nodes: tuple[str, ...] = (),
        test_room: bool = False,
    ) -> WorkloadHandle:
        """``avoid_nodes`` and ``test_room`` are accepted and ignored: this substrate is one host. ``resources`` is accepted and NOT enforced: a child process has no admission gate to
        satisfy, and cgroup limits are the host's concern on this substrate. The enforcement
        boundary is k8s-only and no parity is claimed."""
        if not runnable.command:
            raise ValueError("process backend requires a command")
        # The workspace mounts: the lite/process backend shares the HOST filesystem — there is
        # nothing to bind, so tenant isolation is POSIX instead (vexa_runtime.backends.process.identity): under a
        # root runtime every child drops to a non-root uid — its subject's for a workspace dispatch,
        # its own for anything else — with a fresh private HOME. Anything that stops that refuses
        # the spawn. A non-root runtime's children run as its own uid (said loudly for a dispatch).
        mounts = mount_set(env)
        if len(mounts) > 1:
            log.info("workload %s: %d active workspace mounts: %s",
                     workload_id, len(mounts), ", ".join(m.get("slug", "?") for m in mounts))
        # The child's environment is built from scratch (spec.env.child_environment): host
        # plumbing, the profile's forward list, and the workload's own env. The runtime's own
        # environment — its caller token, and whatever service secrets the host process was started
        # with — never reaches a child.
        child_env = child_environment(env, forward=runnable.forward_env)
        preexec = None
        identity: Optional[ChildIdentity] = None
        if os.geteuid() == 0:
            try:
                identity = self._identity(workload_id, runnable, env)
                preexec = preexec_for(identity, user_namespaces=runnable.user_namespaces)
            except Exception as e:
                self._uids.release(workload_id)
                if identity is not None:
                    remove_home(identity.home, homes_root=self._homes_root)
                log.error("workload %s: REFUSED — isolation could not be applied (%s); a root runtime "
                          "never starts a root child", workload_id, e)
                raise IsolationRefused(f"isolation could not be applied: {e}") from e
            child_env = child_env_for(identity, child_env)
            log.info("workload %s: runs as uid %d (%d supplementary group(s))",
                     workload_id, identity.uid, len(identity.groups))
        else:
            plan_process_isolation(env)          # warns once for a workspace dispatch
        # Capture the child's output to a per-workload file (both streams interleaved, like
        # `docker logs`). Fail-open: if the log dir is unusable we fall back to DEVNULL rather
        # than refusing to start the workload.
        log_path: Optional[str] = None
        out_fd: Optional[int] = None
        try:
            log_path, out_fd = output.open_log(workload_id)
        except (OSError, IsolationRefused) as e:
            log.warning("workload %s: cannot capture output (%s) — falling back to DEVNULL", workload_id, e)
            log_path = None
        try:
            proc = subprocess.Popen(
                runnable.command,
                env=child_env,
                stdout=out_fd if out_fd is not None else subprocess.DEVNULL,
                stderr=subprocess.STDOUT if out_fd is not None else subprocess.DEVNULL,
                start_new_session=True,
                preexec_fn=preexec,   # None only under a non-root runtime
            )
        except Exception:
            self._uids.release(workload_id)
            if identity is not None:
                remove_home(identity.home, homes_root=self._homes_root)
            raise
        finally:
            if out_fd is not None:
                os.close(out_fd)  # the child holds its own fd; ours would only leak
        self._capture[workload_id] = {"log_path": log_path, "reported": False, "reaped": False,
                                      "home": identity.home if identity else None}
        self._children[workload_id] = proc
        records.keep(workload_id, proc.pid, runnable.annotations)
        return WorkloadHandle(id=workload_id, impl=proc)

    def seccomp_profile_state(self, runnable: Runnable) -> str:
        """A child runs under whatever profile the runtime's own container was started with."""
        return "inherited"

    def find(self, workload_id: str) -> Optional[WorkloadHandle]:
        """The handle of a child a previous process of the runtime started, from its record; None
        when there is none. A child that has ended is found too, so its end is seen."""
        record = records.read(workload_id)
        if record is None:
            return None
        return WorkloadHandle(id=workload_id, impl=records.FoundProcess(record["pid"], record["start"], record["uid"]))

    def list_workload_containers(self, workload_id: Optional[str] = None, running_only: bool = False,
                                 timeout_s: Optional[float] = None) -> list[dict]:
        """The children this runtime started, by their records and by this process's own handles:
        ``[{workload_id, name, running, exit_code, annotations, oom}, …]``. ``running_only`` keeps those
        still running. The listing is local and always answers, so ``timeout_s`` bounds nothing. Never raises."""
        found: dict[str, dict] = {}
        try:
            for record in records.read_all():
                running = records.FoundProcess(record["pid"], record["start"], record["uid"]).poll() is None
                found[record["workloadId"]] = {
                    "workload_id": record["workloadId"], "name": record["workloadId"], "running": running,
                    "exit_code": None if running else records.UNSEEN_EXIT,
                    "annotations": record["annotations"], "oom": False,
                }
        except Exception as e:  # noqa: BLE001 — discovery must never crash its caller
            log.warning("workload records could not be read: %s", e)
        for wid, proc in list(self._children.items()):
            code = proc.poll()
            found.setdefault(wid, {"workload_id": wid, "name": wid, "annotations": {}, "oom": False})
            found[wid].update(running=code is None, exit_code=code)
        return [info for wid, info in found.items()
                if (workload_id is None or wid == workload_id) and (info.get("running") or not running_only)]

    def _proc(self, h: WorkloadHandle):
        """The process behind a handle: a child of this process, or one found by its record (a handle
        made from a listing names the workload only). None when there is neither."""
        if isinstance(h._impl, str):  # type: ignore[attr-defined]
            found = self.find(h.id)
            if found is None:
                return None
            h._impl = found._impl  # type: ignore[attr-defined]
        return h._impl  # type: ignore[attr-defined]

    def _release(self, workload_id: str) -> None:
        """Give back what the child held: its workload uid and its HOME, and forget it."""
        state = self._capture.pop(workload_id, None) or {}
        self._children.pop(workload_id, None)
        home = state.pop("home", None)
        if home:
            remove_home(home, homes_root=self._homes_root)
        self._uids.release(workload_id)

    def exit_code(self, h: WorkloadHandle) -> Optional[int]:
        proc = self._proc(h)
        code = proc.poll() if proc is not None else records.UNSEEN_EXIT
        if code is not None:
            records.forget(h.id)
            if isinstance(proc, records.FoundProcess):
                proc.kill_group()
            # A workload that ended — for ANY reason, clean or not — reaps its group on first
            # observation (teardown is guaranteed here, not hoped for). The leader
            # is gone, so its children are already orphaned; SIGKILL the group with no grace. The
            # one-shot guard mirrors the failure-report pattern: exit_code is polled repeatedly.
            if code != 0:
                self._report_failure(h.id, code)
            self._reap_group_once(h)
        return code

    def _reap_group_once(self, h: WorkloadHandle) -> None:
        """Sweep the workload's process group exactly once, on first observation of its exit."""
        state = self._capture.get(h.id)
        if state is None or state["reaped"]:
            return
        state["reaped"] = True
        _signal_group(h._impl.pid, signal.SIGKILL)  # type: ignore[attr-defined]
        self._release(h.id)

    def _report_failure(self, workload_id: str, code: int) -> None:
        """Log the failed workload's output tail — once per workload (exit_code is polled)."""
        state = self._capture.get(workload_id)
        if state is None or state["reported"]:
            return
        state["reported"] = True
        log_path = state["log_path"]
        tail = output.tail(log_path) if log_path else ""
        log.error(
            "workload %s exited %d — output tail (full log: %s):\n%s",
            workload_id, code, log_path or "not captured", tail or "<no output captured>",
        )

    def _suppress_report(self, workload_id: str) -> None:
        """A backend-initiated stop makes the nonzero (signal) exit expected — not an error to tail."""
        state = self._capture.get(workload_id)
        if state is not None:
            state["reported"] = True

    def terminate(self, h: WorkloadHandle) -> None:
        # Only the leader gets the SIGTERM: the bot's graceful-leave contract runs on the leader's
        # SIGTERM handler; a group-wide SIGTERM would also hit Chromium mid-leave. The group sweep
        # rides the observed exit (exit_code) and the kill() escalation, so children never survive.
        proc = self._proc(h)
        if proc is not None and proc.poll() is None:
            self._suppress_report(h.id)
            proc.terminate()

    def kill(self, h: WorkloadHandle) -> None:
        # Force path: SIGKILL the whole group, not just the leader — this is what reaps a child tree
        # the leader would otherwise strand (the grace-expiry escalation of Runtime.stop, and
        # cleanup). The leader is a member of its own group, so this covers it too.
        self._suppress_report(h.id)
        proc = self._proc(h)
        if isinstance(proc, records.FoundProcess):
            proc.kill_group()
        elif proc is not None:
            _signal_group(proc.pid, signal.SIGKILL)

    def cleanup(self, h: WorkloadHandle) -> None:
        self.kill(h)
        proc = self._proc(h)
        try:
            if proc is not None:
                proc.wait(timeout=2)
        except Exception:
            pass
        self._release(h.id)
        self._capture.pop(h.id, None)
        self._children.pop(h.id, None)
        records.forget(h.id)
