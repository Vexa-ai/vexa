"""One pass of the end-every-meeting loop runs all its sweeps when one of them cannot read its rows."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from vexa_meeting_api.boot import loops_bots


class _StoppingRowsDown:
    async def list_stale_stopping(self, older_than_seconds):
        raise ConnectionError("database gone")


def test_a_failed_read_of_stopping_rows_lets_the_later_sweeps_run(monkeypatch):
    ran: list[str] = []

    async def unstarted(repo, runtime, *, end_old, log):
        ran.append("unstarted")

    async def workloads_left(repo, runtime, *, log):
        ran.append("workloads_left")

    monkeypatch.setattr(loops_bots.sweeps, "unstarted_sweep", unstarted)
    monkeypatch.setattr(loops_bots.sweeps, "workloads_left_sweep", workloads_left)
    parts = SimpleNamespace(
        meeting_repo=_StoppingRowsDown(), runtime=None,
        settings=SimpleNamespace(loops=SimpleNamespace(stop_grace=60.0, end_old_unstarted=True)),
        app=SimpleNamespace(state=SimpleNamespace(apply_lifecycle_event=None)))

    asyncio.run(loops_bots.reconcile(parts)())

    assert ran == ["unstarted", "workloads_left"]
