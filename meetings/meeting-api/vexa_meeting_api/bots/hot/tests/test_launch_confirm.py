"""A starting bot asks what to run (bot_hot.confirm, POST /bots/internal/hot/launch): the run recorded at its spawn as the
rollout in force resolves it now, never chosen again, with fresh links.

OFFLINE: an injected source, the in-memory repo and runtime.
"""
from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.hot import autostop, deployment
from vexa_meeting_api.bots.hot.choice import Choice, choose, confirm
from vexa_meeting_api.bots.hot.deployment import default_hot_bots
from vexa_meeting_api.bots.hot.hot_bots import HotBots
from vexa_meeting_api.bots.hot.launch_config import ENV_VAR
from vexa_meeting_api.bots.hot.report import sanitize_report
from vexa_meeting_api.bots.hot.run import resolve
from vexa_meeting_api.bots.hot.run_shape import IMAGE_RUN
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.hot.tests.test_bot_hot import KEY, ROOM, Source, conforms, doc, sign, spawn, variant

ROUTE = "/bots/internal/hot/launch"
INTERNAL = "internal-secret-0123456789abcdef"


def recorded(d, v=None):
    return choose(d, user_id=1, platform="google_meet", native_meeting_id=ROOM,
                     stopped={}).record() if v is None else Choice(resolve(d, v), "everyone", d["rev"]).record()


def test_the_recorded_variant_runs_while_the_rollout_holds_it():
    d = doc(variants=[variant(join="j2")])
    run, same = confirm(d, recorded(d), {})
    assert (run.name, same) == ("v", True)
    # a later revision that holds the same variant with the same content: still it
    later, same = confirm({**d, "rev": 9}, recorded(d), {})
    assert (later.name, later.fingerprint, same) == ("v", run.fingerprint, True)


def test_a_variant_stopped_since_the_spawn_gives_way_to_the_default_and_then_the_image():
    d = doc(default={"join": "image", "capture": "c2"}, variants=[variant(join="j2")])
    rec = recorded(d)
    v = resolve(d, d["variants"][0])
    run, same = confirm(d, rec, {v.content: "why"})
    assert (run.name, same) == ("default", False) and run.code["capture"][0] == "c2" and run.code["join"] is None
    default = resolve(d, None)
    run, same = confirm(d, rec, {v.content: "why", default.content: "why"})
    assert run.is_image and not same


def test_a_variant_gone_or_changed_is_never_chosen_again():
    d = doc(variants=[variant(join="j2"), variant("w", join="j2", capture="c2")])
    rec = recorded(d)
    assert rec["variant"] == "v"
    assert confirm(doc(variants=[variant("w", join="j2")]), rec, {})[0].name == "default"          # gone
    changed = doc(variants=[variant(join="j2", settings={"names": {"claimMinShare": 0.7}})])
    run, same = confirm(changed, rec, {})
    assert run.name == "default" and not same                                                        # another content


def test_off_no_rollout_or_an_unknown_verdict_is_the_image():
    d = doc(variants=[variant(join="j2")])
    rec = recorded(d)
    for given, stopped in ((None, {}), ({**d, "off": True}, {}), (d, None)):
        run, same = confirm(given, rec, stopped)
        assert run.is_image and not same
    assert confirm(d, None, {})[0].name == "default"
    assert confirm(None, None, {}) == (IMAGE_RUN, True)


class Fresh(Source):
    """A source whose every link is new."""

    def link(self, key):
        self.content["n"] = self.content.get("n", 0) + 1
        return f"https://s.example/b/{key}?sig={self.content['n']}"


def _app(monkeypatch, content):
    monkeypatch.setattr(deployment, "_default", HotBots(keys={"k": KEY.public_key()}, source=Fresh(content)))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m = spawn(repo, runtime)
    sent = json.loads(runtime.specs[0]["env"][ENV_VAR])
    session = [s for s in repo.sessions if s["meeting_id"] == m["id"]][-1]["session_uid"]
    client = TestClient(create_app(meeting_repo=repo, runtime=runtime, internal_secret=INTERNAL))
    ask = lambda: client.post(ROUTE, json={"connection_id": session}, headers={"x-internal-secret": INTERNAL})  # noqa: E731
    return repo, m, sent, ask, client, session


def test_the_route_answers_the_recorded_run_with_fresh_links(monkeypatch):
    d = doc(variants=[variant("canary", match={"test_rooms": True}, join="j2", capture="c2")])
    content = {"rollout.json": sign(d)}
    _repo, _m, sent, ask, _c, _s = _app(monkeypatch, content)
    r = ask()
    assert r.status_code == 200, r.text
    body = r.json()
    conforms(body["launch"], "Launch")
    assert body["same"] is True
    assert body["launch"]["join"]["sha256"] == sent["join"]["sha256"] and body["launch"]["join"]["url"] != sent["join"]["url"]
    assert ask().json()["launch"]["join"]["url"] != body["launch"]["join"]["url"]


def test_a_variant_stopped_after_the_spawn_answers_the_default(monkeypatch):
    d = doc(default={"join": "image", "capture": "c2"},
            variants=[variant("canary", match={"test_rooms": True}, join="j2")])
    _repo, m, sent, ask, _c, _s = _app(monkeypatch, {"rollout.json": sign(d)})
    assert sent["join"]["version"] == "j2"
    canary = resolve(d, d["variants"][0])
    hot = default_hot_bots()
    hot._watch._held[canary.content] = "stopped since"                       # as a look that found it would
    hot._watch._verdict = autostop.Verdict(everyone={canary.content: "stopped since"})
    body = ask().json()
    assert body["same"] is False and "join" not in body["launch"] and body["launch"]["capture"]["version"] == "c2"


def test_a_stranger_or_an_older_session_is_answered_nothing_of_the_run(monkeypatch):
    d = doc(variants=[variant("canary", match={"test_rooms": True}, join="j2")])
    repo, m, _sent, ask, client, session = _app(monkeypatch, {"rollout.json": sign(d)})
    assert client.post(ROUTE, json={"connection_id": session}).status_code == 401
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="newer"))
    assert ask().json() == {"launch": {"schema": "bot-hot.v1"}, "same": False}


def test_with_hot_bots_off_the_route_answers_the_image(monkeypatch):
    monkeypatch.setattr(deployment, "_default", None)
    client = TestClient(create_app(meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient(), internal_secret=INTERNAL))
    r = client.post(ROUTE, json={"connection_id": "x"}, headers={"x-internal-secret": INTERNAL})
    assert r.json() == {"launch": {"schema": "bot-hot.v1"}, "same": False}


def test_a_launch_told_to_run_something_else_says_nothing_about_its_variant():
    row = {"status": "failed", "chosen": {"reason": "everyone", "join": {"version": "j2"}},
           "ran": {"join": {"source": "bundle"}, "confirm": "changed"}}
    assert autostop.outcome(row) is None
    assert autostop.outcome({**row, "ran": {"join": {"source": "bundle"}, "confirm": "same"}}) is False
    assert sanitize_report({"settings": {}, "problems": [], "confirm": "changed"})["confirm"] == "changed"
    assert "confirm" not in sanitize_report({"settings": {}, "problems": [], "confirm": "other"})


def test_a_bot_asks_with_its_own_session_s_token_and_no_other(monkeypatch):
    from vexa_meeting_api.doors.inbound import meeting_token

    secret = "test-admin-token"
    d = doc(variants=[variant("canary", match={"test_rooms": True}, join="j2")])
    repo, _m, _sent, _ask, _c, session = _app(monkeypatch, {"rollout.json": sign(d)})
    client = TestClient(create_app(meeting_repo=repo, runtime=FakeRuntimeClient(), token_secret=secret))
    mine = meeting_token.mint_meeting_token(_m["id"], 1, "google_meet", ROOM, secret=secret, session_uid=session)
    other = meeting_token.mint_meeting_token(_m["id"], 1, "google_meet", ROOM, secret=secret, session_uid="another")
    r = client.post(ROUTE, json={"connection_id": session}, headers={"Authorization": f"Bearer {mine}"})
    assert r.status_code == 200 and r.json()["same"] is True and r.json()["launch"]["join"]["version"] == "j2"
    assert client.post(ROUTE, json={"connection_id": session}, headers={"Authorization": f"Bearer {other}"}).status_code == 401
