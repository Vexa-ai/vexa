"""A first chat from a new user: the user's workspace exists before the worker starts.

The runtime mounts the user's folder of the workspace store and refuses to start a worker whose
folder is missing, so the dispatcher creates it from the seed first and leaves an existing one alone.
Two first requests at once create one workspace; a creation that fails starts no worker and answers 503;
an id that cannot name a person's folder is refused with 400.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from control_plane.api import create_app
from control_plane.dispatch import Dispatcher
from shared.config import load_settings
from tests.test_api import _FakeIdentity, _FakeReader, _FakeRuntime, _model_creds_configured  # noqa: F401


def _provisioning_app(tmp_path, monkeypatch, runtime=None):
    from control_plane.workspace_reader import WorkspaceReader
    seed = tmp_path / "seed"
    (seed / "agents").mkdir(parents=True)
    (seed / "CLAUDE.md").write_text("root\n")
    (seed / "agents" / "meeting.md").write_text("cfg\n")
    monkeypatch.setenv("VEXA_WORKSPACE_SEED_DIR", str(seed))
    store = tmp_path / "store"
    store.mkdir()   # the store root is a mounted volume in production: it exists before any request
    monkeypatch.setenv("VEXA_WORKSPACES_DIR", str(store))
    runtime = runtime if runtime is not None else _FakeRuntime()
    c = TestClient(create_app(
        Dispatcher(load_settings(), runtime, _FakeIdentity()),
        stream_reader=_FakeReader(), reader=WorkspaceReader(str(store)),
    ))
    return c, runtime, store


def _git_log(ws):
    import subprocess
    return subprocess.run(["git", "log", "--format=%H %s"], cwd=str(ws), capture_output=True,
                          text=True, check=True).stdout.splitlines()


def test_chat_provisions_workspace_for_new_subject_before_spawn(tmp_path, monkeypatch):
    store_ref = {}

    class _AssertingRuntime(_FakeRuntime):
        def spawn(self, workload_id, profile, env):
            # the invariant the docker engine enforces: the subpath exists WHEN the worker starts
            ws = store_ref["store"] / "u_new"
            store_ref["existed_at_spawn"] = (ws / ".git").exists()
            return super().spawn(workload_id, profile, env)

    c, runtime, store = _provisioning_app(tmp_path, monkeypatch, _AssertingRuntime())
    store_ref["store"] = store
    assert not (store / "u_new").exists()

    r = c.post("/api/chat", headers={"X-User-Id": "u_new"}, json={"prompt": "hi", "session": "s1"})

    assert r.status_code == 200
    assert store_ref["existed_at_spawn"] is True
    assert len(runtime.spawned) == 1
    assert (store / "u_new" / "CLAUDE.md").read_text() == "root\n"           # seeded from the template
    assert (store / ".system" / "u_new" / ".git").exists()                   # private _system tier too


def test_chat_leaves_an_initialized_workspace_untouched(tmp_path, monkeypatch):
    c, runtime, store = _provisioning_app(tmp_path, monkeypatch)
    h = {"X-User-Id": "u_jane"}
    assert c.post("/api/workspace/init", headers=h).status_code == 201
    before = _git_log(store / "u_jane")

    r = c.post("/api/chat", headers=h, json={"prompt": "hi", "session": "s1"})

    assert r.status_code == 200 and len(runtime.spawned) == 1
    assert _git_log(store / "u_jane") == before                              # no re-seed, no new commit
    again = c.post("/api/workspace/init", headers=h)                         # explicit init unchanged
    assert again.status_code == 201 and again.json()["already_initialized"] is True


def test_first_chats_and_init_at_once_create_one_workspace(tmp_path, monkeypatch):
    c, runtime, store = _provisioning_app(tmp_path, monkeypatch)
    h = {"X-User-Id": "u_race"}

    def hit(i):
        if i % 2:
            return c.post("/api/workspace/init", headers=h)
        return c.post("/api/chat", headers=h, json={"prompt": "hi", "session": f"s{i}"})

    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(hit, range(8)))

    assert all(r.status_code in (200, 201) for r in answers), [(r.status_code, r.text) for r in answers]
    assert sum(r.json()["seeded"] for r in answers if r.status_code == 201) <= 1
    log = _git_log(store / "u_race")
    assert len(log) == 1 and log[0].endswith(" seed")
    assert len(_git_log(store / ".system" / "u_race")) == 1
    assert len(runtime.spawned) == 4


def test_a_workspace_that_cannot_be_created_answers_503_and_starts_no_worker(tmp_path, monkeypatch, caplog):
    import shared.seeding as seeding
    c, runtime, _ = _provisioning_app(tmp_path, monkeypatch)
    h = {"X-User-Id": "u_fail"}

    def boom(ws, seed_dir):
        raise OSError("disk exploded token=do-not-show")

    with monkeypatch.context() as broken:
        broken.setattr(seeding, "seed_workspace", boom)
        r = c.post("/api/chat", headers=h, json={"prompt": "hi", "session": "s1"})
    assert r.status_code == 503 and "workspace" in r.json()["detail"]
    assert "do-not-show" not in r.text and "do-not-show" not in caplog.text
    assert runtime.spawned == []

    assert c.post("/api/chat", headers=h, json={"prompt": "hi", "session": "s1"}).status_code == 200
    assert len(runtime.spawned) == 1                                         # the next try works


@pytest.mark.parametrize("who", ["../escape", "a/b", ".", ".system", "_global"])
def test_an_id_that_is_a_path_is_refused_and_writes_nothing(tmp_path, monkeypatch, who):
    c, runtime, store = _provisioning_app(tmp_path, monkeypatch)
    h = {"X-User-Id": who}
    assert c.post("/api/chat", headers=h, json={"prompt": "hi", "session": "s1"}).status_code == 400
    assert c.post("/api/workspace/init", headers=h).status_code == 400
    assert runtime.spawned == [] and list(store.iterdir()) == [] and not (tmp_path / "escape").exists()
