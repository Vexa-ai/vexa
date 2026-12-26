"""What a restarted runtime must know of a child it started: its pid, when that process started, and its
launch record (no env, no address that could carry a credential). One file per workload, ``<id>.pid``, in
the log dir, which under a root runtime only root controls; a runtime that does not run as root keeps and
reads records only in a log dir it owns that nobody else can write. A pid is trusted only while the process
that holds it started at the recorded time, so a pid the kernel has given to another process is never
signalled.
Where there is no ``/proc`` nothing is kept, and a restarted runtime finds no child, as before."""
from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import time
from typing import Mapping, Optional

from vexa_runtime.backends.process.output import log_dir, open_log_dir
from vexa_runtime.spec.names import name_component

log = logging.getLogger("vexa_runtime.process")

SUFFIX = ".pid"
#: The answer for a child whose end this process did not see: it does not read as a clean exit.
UNSEEN_EXIT = 1
_MAX_BYTES = 64 * 1024


def _stat(pid: int, proc: str = "/proc") -> Optional[tuple[str, str]]:
    """The state and the start (clock ticks since boot) of the process ``pid`` (``/proc/<pid>/stat``,
    fields 3 and 22); None when no process holds that pid."""
    try:
        with open(os.path.join(proc, str(pid), "stat"), "rb") as f:
            stat = f.read().decode("ascii", errors="replace")
    except OSError:
        return None
    fields = stat[stat.rfind(")") + 2:].split()
    return (fields[0], fields[19]) if len(fields) >= 20 else None


def _uid(pid: int, proc: str = "/proc") -> Optional[int]:
    """The real uid of the process ``pid``; None when there is none."""
    try:
        with open(os.path.join(proc, str(pid), "status"), "rb") as f:
            for line in f:
                if line.startswith(b"Uid:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _group_uids(pgid: int, proc: str = "/proc") -> set[int]:
    """The uids of the processes in the process group ``pgid``."""
    uids: set[int] = set()
    try:
        entries = os.listdir(proc)
    except OSError:
        return uids
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(os.path.join(proc, entry, "stat"), "rb") as f:
                stat = f.read().decode("ascii", errors="replace")
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 2:].split()
        if len(fields) > 2 and fields[2] == str(pgid):
            uid = _uid(int(entry), proc)
            if uid is not None:
                uids.add(uid)
    return uids


def process_start(pid: int) -> Optional[str]:
    """When the running process ``pid`` started; None when there is none, or it has ended."""
    stat = _stat(pid)
    return stat[1] if stat is not None and stat[0] != "Z" else None


def keep(workload_id: str, pid: int, annotations: Mapping[str, str]) -> None:
    """Write the child's record. A record that cannot be written costs the child only its finding after a
    restart of the runtime, never its start."""
    start, uid = process_start(pid), _uid(pid)
    if start is None or uid is None:
        return
    body = json.dumps({"workloadId": workload_id, "pid": pid, "start": start, "uid": uid,
                       "annotations": dict(annotations)})
    try:
        dir_fd = _records_dir()
        if dir_fd is None:
            return
        try:
            fd = os.open(_name(workload_id), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=dir_fd)
        finally:
            os.close(dir_fd)
        try:
            os.write(fd, body.encode())
        finally:
            os.close(fd)
    except Exception as e:  # noqa: BLE001
        log.warning("workload %s: its record could not be kept, so a restarted runtime will not find it: %s",
                    workload_id, e)


def forget(workload_id: str) -> None:
    """Remove the child's record, once its end is seen or it is cleaned up."""
    dir_fd = _records_dir()
    if dir_fd is None:
        return
    try:
        os.unlink(_name(workload_id), dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("workload %s: its record could not be removed: %s", workload_id, e)
    finally:
        os.close(dir_fd)


def read_all() -> list[dict]:
    """Every record that can be read: ``{workloadId, pid, start, annotations}``. One that cannot is skipped."""
    dir_fd = _records_dir()
    if dir_fd is None:
        return []
    out = []
    try:
        for name in os.listdir(dir_fd):
            if name.endswith(SUFFIX):
                record = _read(dir_fd, name)
                if record is not None:
                    out.append(record)
    finally:
        os.close(dir_fd)
    return out


def read(workload_id: str) -> Optional[dict]:
    """The workload's record, or None."""
    dir_fd = _records_dir()
    if dir_fd is None:
        return None
    try:
        record = _read(dir_fd, _name(workload_id))
    finally:
        os.close(dir_fd)
    return record if record is not None and record["workloadId"] == workload_id else None


def _records_dir() -> Optional[int]:
    """The log dir, opened, when records may be kept there; None otherwise. A runtime that does not run as
    root uses it only when it owns it and nobody else can write it: another user's records are never
    read, and nobody else can place a link or a record there."""
    try:
        dir_fd = open_log_dir()
    except Exception:  # noqa: BLE001 — no log dir, no record
        return None
    if os.geteuid() != 0:
        st = os.fstat(dir_fd)
        if st.st_uid != os.geteuid() or st.st_mode & 0o022:
            os.close(dir_fd)
            log.warning("%s is not this runtime's alone: no workload record is kept or read there", log_dir())
            return None
    return dir_fd


def _name(workload_id: str) -> str:
    return f"{name_component(workload_id)}{SUFFIX}"


def _read(dir_fd: int, name: str) -> Optional[dict]:
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        record = json.loads(os.read(fd, _MAX_BYTES))
    except ValueError:
        log.warning("workload record %s cannot be read; it is skipped", name)
        return None
    finally:
        os.close(fd)
    if not (isinstance(record, dict) and isinstance(record.get("workloadId"), str)
            and type(record.get("pid")) is int and record["pid"] > 1 and isinstance(record.get("start"), str)
            and type(record.get("uid")) is int and isinstance(record.get("annotations"), dict)):
        log.warning("workload record %s cannot be read; it is skipped", name)
        return None
    return record


class FoundProcess:
    """A child a previous process of the runtime started, found by its record: the part of
    ``subprocess.Popen`` the backend uses. Its exit code cannot be read, so its end reads as
    ``UNSEEN_EXIT``. Its pid is signalled only while it still names the recorded process. Its group is
    signalled while its leader is that process, or, once the leader is gone and no process holds its
    pid, while a member of the group still runs as the child's uid."""

    def __init__(self, pid: int, start: str, uid: int) -> None:
        self.pid = pid
        self._start = start
        self._uid = uid
        self._group_ended = False

    def poll(self) -> Optional[int]:
        return None if process_start(self.pid) == self._start else UNSEEN_EXIT

    def terminate(self) -> None:
        if self.poll() is None:
            try:
                os.kill(self.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def kill_group(self) -> None:
        """SIGKILL the child's whole group, once its leader is gone too."""
        if self._group_ended:
            return
        stat = _stat(self.pid)
        if stat is not None and stat[1] != self._start:
            self._group_ended = True       # the pid names another process now: its group is not ours
            return
        if stat is None and self._uid not in _group_uids(self.pid):
            self._group_ended = True       # nothing of the child runs in that group
            return
        try:
            os.killpg(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError as e:
            log.error("workload group %d: cannot signal (%s) — orphans may survive (non-root runtime?)",
                      self.pid, e)
        if self.poll() is not None:
            self._group_ended = True

    def wait(self, timeout: Optional[float] = None) -> int:
        deadline = None if timeout is None else time.monotonic() + timeout
        while (code := self.poll()) is None:
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(f"pid {self.pid}", timeout)
            time.sleep(0.05)
        return code
