"""L2: the uid range a workload with no subject (a meeting bot) takes its uid from — vexa_runtime.backends.process.identity.

A runtime inside a rootless container maps only 65,536 ids, so the default range above 1.5e9 cannot be switched
to there (EINVAL on every spawn). ``RUNTIME_WORKLOAD_UID_BASE`` / ``RUNTIME_WORKLOAD_UID_SLOTS`` name a range
inside the mapped one. Offline: the range is read from a mapping, and WorkloadUids hands out uids from it.
"""
from __future__ import annotations

import pytest

from vexa_runtime.backends.process import errors
from vexa_runtime.backends.process import ids
from vexa_runtime.backends.process.ids import WorkloadUids, workload_uid_range


def test_default_range_is_unchanged():
    assert workload_uid_range({}) == (ids.WORKLOAD_UID_BASE, ids.WORKLOAD_UID_SLOTS)


def test_blank_values_mean_the_default():
    assert workload_uid_range({"RUNTIME_WORKLOAD_UID_BASE": " ", "RUNTIME_WORKLOAD_UID_SLOTS": ""}) == (
        ids.WORKLOAD_UID_BASE, ids.WORKLOAD_UID_SLOTS)


def test_a_range_inside_a_rootless_namespace():
    assert workload_uid_range({"RUNTIME_WORKLOAD_UID_BASE": "40000", "RUNTIME_WORKLOAD_UID_SLOTS": "20000"}) == (40000, 20000)


@pytest.mark.parametrize("env", [
    {"RUNTIME_WORKLOAD_UID_BASE": "forty"},
    {"RUNTIME_WORKLOAD_UID_BASE": "-5"},
    {"RUNTIME_WORKLOAD_UID_BASE": "999"},
    {"RUNTIME_WORKLOAD_UID_SLOTS": "0"},
    {"RUNTIME_WORKLOAD_UID_BASE": "4294967000", "RUNTIME_WORKLOAD_UID_SLOTS": "1000"},
    # the ids of subjects and shared workspaces, met from below, inside, and by the slots left at their default
    {"RUNTIME_WORKLOAD_UID_BASE": "90000", "RUNTIME_WORKLOAD_UID_SLOTS": "10001"},
    {"RUNTIME_WORKLOAD_UID_BASE": "200000", "RUNTIME_WORKLOAD_UID_SLOTS": "1"},
    {"RUNTIME_WORKLOAD_UID_BASE": "1399999999", "RUNTIME_WORKLOAD_UID_SLOTS": "1"},
    {"RUNTIME_WORKLOAD_UID_BASE": "40000"},
])
def test_a_bad_range_is_refused_not_clamped(env):
    with pytest.raises(ValueError):
        workload_uid_range(env)


def test_a_range_may_touch_the_subjects_ids_from_either_side():
    assert workload_uid_range({"RUNTIME_WORKLOAD_UID_BASE": "99990", "RUNTIME_WORKLOAD_UID_SLOTS": "10"}) == (99990, 10)
    assert workload_uid_range({"RUNTIME_WORKLOAD_UID_BASE": "1400000000", "RUNTIME_WORKLOAD_UID_SLOTS": "10"}) == (
        1400000000, 10)


@pytest.mark.parametrize("account, group", [(50000, 7), (7, 50000), (None, 50000)])
def test_a_range_that_holds_an_account_of_the_host_is_refused(monkeypatch, account, group):
    from types import SimpleNamespace as NS
    monkeypatch.setattr(ids.pwd, "getpwall", lambda: [NS(pw_uid=account, pw_gid=group)] if account else [])
    monkeypatch.setattr(ids.grp, "getgrall", lambda: [NS(gr_gid=group)])
    with pytest.raises(ValueError, match="50000"):
        workload_uid_range({"RUNTIME_WORKLOAD_UID_BASE": "40000", "RUNTIME_WORKLOAD_UID_SLOTS": "20000"})
    assert workload_uid_range({}) == (ids.WORKLOAD_UID_BASE, ids.WORKLOAD_UID_SLOTS)


def test_workload_uids_take_the_configured_range(monkeypatch):
    monkeypatch.setenv("RUNTIME_WORKLOAD_UID_BASE", "40000")
    monkeypatch.setenv("RUNTIME_WORKLOAD_UID_SLOTS", "3")
    live = {40000}
    uids = WorkloadUids(live_uids=lambda: live)
    assert uids.acquire("bot-a") == 40001          # 40000 is still held by a live process
    assert uids.acquire("bot-b") == 40002
    with pytest.raises(errors.IsolationRefused):
        uids.acquire("bot-c")                      # the range is full: refused, never a uid outside it
    uids.release("bot-a")
    assert uids.acquire("bot-c") == 40001


def test_explicit_arguments_still_win(monkeypatch):
    monkeypatch.setenv("RUNTIME_WORKLOAD_UID_BASE", "40000")
    uids = WorkloadUids(base=ids.WORKLOAD_UID_BASE, slots=2, live_uids=lambda: set())
    assert uids.acquire("bot") == ids.WORKLOAD_UID_BASE
