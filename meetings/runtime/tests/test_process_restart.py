"""A runtime on the process backend that restarts alone finds the children the previous process started, by
their records: it answers for them, sees them end, and stops them with their whole group."""
from __future__ import annotations

import os
import time

from vexa_runtime.backends.process.backend import ProcessBackend
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec
from vexa_runtime.workload.runtime import Runtime


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def _drop_dir(tmp_path):
    """A directory any child can write (under a root runtime children run as other uids)."""
    drop = tmp_path / "drop"
    drop.mkdir()
    os.chmod(drop, 0o1777)
    for d in (tmp_path, tmp_path.parent, tmp_path.parent.parent):   # pytest's own dirs are 0700
        os.chmod(d, 0o755)
    return drop


def _wait_for(path, timeout: float = 20.0) -> int:
    deadline = time.time() + timeout
    while not (path.exists() and path.read_text().strip()):
        assert time.time() < deadline, f"the workload never wrote {path}"
        time.sleep(0.01)
    return int(path.read_text().strip())


def _runtime(script: str) -> Runtime:
    return Runtime(ProcessBackend(), {"w": Runnable(command=["sh", "-c", script])}, grace_sec=2.0)


def test_a_restarted_runtime_stops_the_child_the_previous_one_started(monkeypatch, tmp_path):
    monkeypatch.setenv("PROCESS_LOG_DIR", str(tmp_path / "logs"))
    pidfile = _drop_dir(tmp_path) / "grandchild"
    script = f"sleep 600 & echo $! > {pidfile}; wait"
    _runtime(script).create(WorkloadSpec(workloadId="mtg-1", profile="w", env={}))
    grandchild = _wait_for(pidfile)

    restarted = _runtime(script)
    assert restarted.get("mtg-1").state is RuntimeState.running
    restarted.stop("mtg-1")

    deadline = time.time() + 5
    while _alive(grandchild) and time.time() < deadline:
        time.sleep(0.02)
    assert not _alive(grandchild), "the child's group survived the stop"


def test_a_restarted_runtime_sees_the_child_end(monkeypatch, tmp_path):
    monkeypatch.setenv("PROCESS_LOG_DIR", str(tmp_path / "logs"))
    pidfile = _drop_dir(tmp_path) / "leader"
    script = f"echo $$ > {pidfile}; sleep 600"
    _runtime(script).create(WorkloadSpec(workloadId="mtg-1", profile="w", env={}))
    leader = _wait_for(pidfile)

    restarted = _runtime(script)
    assert restarted.adopt() == 1
    assert restarted.get("mtg-1").state is RuntimeState.running
    os.kill(leader, 9)
    deadline = time.time() + 5
    while _alive(leader) and time.time() < deadline:
        time.sleep(0.02)
    assert restarted.notice_ended() == ["mtg-1"]
    status = restarted.get("mtg-1")
    assert (status.state, status.stopReason) == (RuntimeState.stopped, StopReason.failed)


def test_a_runtime_not_run_as_root_keeps_no_record_in_a_dir_it_does_not_own(monkeypatch, tmp_path):
    from vexa_runtime.backends.process import records

    logs = tmp_path / "logs"
    logs.mkdir()
    planted = {"workloadId": "mtg-1", "pid": os.getpid(), "start": records.process_start(os.getpid()),
               "uid": os.getuid(), "annotations": {}}
    (logs / "mtg-1.pid").write_text(__import__("json").dumps(planted))
    monkeypatch.setenv("PROCESS_LOG_DIR", str(logs))
    monkeypatch.setattr(os, "geteuid", lambda: os.getuid() + 4242)   # the dir is someone else's
    assert records.read("mtg-1") is None and records.read_all() == []
    records.keep("mtg-2", os.getpid(), {})
    assert not (logs / "mtg-2.pid").exists()


def test_a_found_childs_group_is_killed_only_while_one_of_its_members_runs_as_the_child(monkeypatch):
    from vexa_runtime.backends.process import records

    killed = []
    monkeypatch.setattr(records, "_stat", lambda pid: None)                 # the leader is gone
    monkeypatch.setattr(records.os, "killpg", lambda pgid, sig: killed.append(pgid))
    monkeypatch.setattr(records, "_group_uids", lambda pgid: {2001})
    records.FoundProcess(424242, "1", 3001).kill_group()                    # its pid now names another group
    assert killed == []
    records.FoundProcess(424242, "1", 2001).kill_group()
    assert killed == [424242]
