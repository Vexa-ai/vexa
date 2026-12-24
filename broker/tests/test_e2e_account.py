"""e2e/account.py: a test person's meetings Grant made active with a runner-made account's key, and that key's end.

Fakes only: the store (conftest.FakeStore), the core's Grant reader, the sign-in's checks and writes, the runner. No network.
"""
from __future__ import annotations

import contextlib
import threading
from datetime import datetime, timedelta, timezone

import pytest

from vexa_broker.e2e import account as e2e
from vexa_broker.connections import grants as gr
from vexa_broker.connections.grants import Refused

from conftest import FakeStore

OWNER = "11111111-1111-4111-8111-111111111111"
TP = "22222222-2222-4222-8222-222222222222"
GID = "33333333-3333-4333-8333-333333333333"
CONN = "vexa-meetings"
KEY = "vx-fixture-key-not-real"
T0 = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.t = T0.timestamp()

    def __call__(self):
        return self.t


class FakeBroker:
    def __init__(self):
        self.store = FakeStore()


class FakeGrants:
    def __init__(self, hours=1.0):
        self.grant = {"id": GID, "by": TP, "at": T0.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "body": {"kind": "Grant", "connection": CONN, "person": TP, "automation": "a",
                               "expires": (T0 + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")}}

    def fetch(self, gid):
        return (self.grant, []) if gid == GID else (None, [])


class FakeSignIn:
    def __init__(self, grants):
        self.grants, self.writer, self.active, self.events = grants, object(), [], []
        self.refuse = None
        self._lock = threading.Lock()

    def _checked(self, gid, actor):
        if self.refuse:
            raise Refused(self.refuse)
        g, _ = self.grants.fetch(gid)
        if g is None or g["body"]["person"] != actor:
            raise Refused("grant_void")
        return g["body"], {"name": CONN}

    @contextlib.contextmanager
    def _grant_lock(self, gid):
        yield

    def _write_active(self, gid, source):
        self.active.append((gid, source))

    def connect_event(self, gid, name, ebody):
        self.events.append((gid, name, ebody))
        return True


class FakeRunner:
    def __init__(self):
        self.creates, self.deletes, self.replies = [], [], {}
        self.create_fails = self.create_refused = False

    def ask_create(self, rid, person):
        assert person == TP
        if self.create_fails:
            raise gr.Failed("e2e_runner_unreachable", 30)
        if self.create_refused:
            raise Refused("e2e_runner_refused")
        self.creates.append(rid)

    def reply(self, rid, person):
        assert person == TP
        got = self.replies.get(rid)
        if isinstance(got, Exception):
            raise got
        return got

    def ask_delete(self, rid, person):
        self.deletes.append(person)


@pytest.fixture
def world():
    b, clock, grants = FakeBroker(), Clock(), FakeGrants()
    keys = gr.KeptKeys(b, grants=grants)
    si, runner = FakeSignIn(grants), FakeRunner()
    acc = e2e.E2EAccounts(b, sign_in=si, keys=keys, grants=grants, owner=OWNER, connection=CONN, runner=runner, now=clock)
    return acc, keys, si, runner, clock, grants


HUMAN = {"role": "human", "actor": TP}


def made(world):
    """asked, the runner asked, its reply kept"""
    acc, keys, si, runner, clock, _ = world
    assert acc.start(GID, HUMAN, {"owner": OWNER}) == {"status": "requested", "connection_id": GID}
    acc.tick()
    runner.replies[runner.creates[-1]] = (4242, KEY)
    acc.tick()


def test_kept_as_a_sign_in_keeps_one(world):
    acc, keys, si, runner, clock, _ = world
    made(world)
    assert keys.get(GID, CONN) == KEY
    assert si.active == [(GID, "broker:" + CONN)]
    assert si.events == [(GID, CONN, {"event_type": "grant.connected", "person": TP, "grant": GID, "account": 4242})]
    idx = acc._index()[GID]
    assert idx["state"] == "kept" and KEY not in repr(idx)                 # the key lives only under the Grant


@pytest.mark.parametrize("who,body,reason", [
    ({"role": "agent", "actor": TP}, {"owner": OWNER}, "person_only"),
    (HUMAN, {"owner": "44444444-4444-4444-8444-444444444444"}, "e2e_owner"),
    (HUMAN, {"owner": OWNER, "extra": 1}, "e2e_owner"),
    (HUMAN, {"owner": OWNER, "end": "yes"}, "e2e_owner"),
    (HUMAN, [OWNER], "e2e_owner"),
    ({"role": "human", "actor": OWNER}, {"owner": OWNER}, "grant_void"),     # the owner is not the test person
])
def test_refused_asks(world, who, body, reason):
    acc = world[0]
    with pytest.raises(Refused) as r:
        acc.start(GID, who, body)
    assert r.value.reason == reason
    assert acc._index() == {}


def test_off_without_a_runner(world):
    acc = world[0]
    acc.runner = None
    with pytest.raises(Refused) as r:
        acc.start(GID, HUMAN, {"owner": OWNER})
    assert r.value.reason == "e2e_off"


def test_a_grant_longer_than_the_hour_is_refused(world):
    acc, *_, grants = world
    grants.grant["body"]["expires"] = (T0 + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with pytest.raises(Refused) as r:
        acc.start(GID, HUMAN, {"owner": OWNER})
    assert r.value.reason == "e2e_grant_too_long"


def test_asked_once_per_grant(world):
    acc = world[0]
    acc.start(GID, HUMAN, {"owner": OWNER})
    with pytest.raises(Refused) as r:
        acc.start(GID, HUMAN, {"owner": OWNER})
    assert r.value.reason == "e2e_already_asked"


def test_bot_only_from_the_persons_own_session(world):
    acc = world[0]
    made(world)
    acc.guard({"call": "bot.start", "grant": GID})                       # the connections door: no run_as, no relay
    acc.guard({"call": "bot.stop", "grant": GID})
    for req, why in (({"call": "bot.start", "grant": GID, "run_as": "auto"}, "e2e_person_only"),   # the calendar's join
                     ({"call": "bot.start", "grant": GID, "run_as": None}, "e2e_person_only"),
                     ({"call": "bot.start", "grant": GID, "relay": True}, "e2e_typed_link_only"),
                     ({"call": "bot.stop", "grant": GID, "relay": True}, "e2e_typed_link_only")):
        with pytest.raises(Refused) as r:
            acc.guard(req)
        assert r.value.reason == why
    acc.guard({"call": "bot.start", "grant": "55555555-5555-4555-8555-555555555555", "run_as": "auto"})   # not an e2e Grant


@pytest.mark.parametrize("call", sorted(e2e.E2E_READS))
def test_reads_of_its_own_calls_from_the_person_or_the_relay(world, call):
    acc = world[0]
    made(world)
    acc.guard({"call": call, "grant": GID})
    acc.guard({"call": call, "grant": GID, "relay": True})
    with pytest.raises(Refused) as r:
        acc.guard({"call": call, "grant": GID, "run_as": "auto"})        # no automation reads it either
    assert r.value.reason == "e2e_person_only"


@pytest.mark.parametrize("call", ["account.checkout", "account.keys", "account.balance", "account.state", "account.history",
                                  "account.usage", "account.plan", "bot_accounts.open", "bot_accounts.session",
                                  "bot_accounts.ticket", "bot_accounts.list", "bot_accounts.default", "bot_accounts.remove",
                                  "bot_accounts.close", "bot_accounts.verify", "meeting.auto_join", "meeting.delete",
                                  "meeting.delete_native", "connect", "webhook.get", "anything.new"])
def test_every_other_call_is_refused(world, call):
    acc = world[0]
    made(world)
    for req in ({"call": call, "grant": GID}, {"call": call, "grant": GID, "relay": True}):
        with pytest.raises(Refused) as r:
            acc.guard(req)
        assert r.value.reason == "e2e_call_refused"
    acc.guard({"call": call, "grant": "55555555-5555-4555-8555-555555555555"})   # any other Grant: untouched


def test_the_guard_holds_while_asked_before_any_key(world):
    acc = world[0]
    acc.start(GID, HUMAN, {"owner": OWNER})
    with pytest.raises(Refused):
        acc.guard({"call": "account.checkout", "grant": GID})


@pytest.mark.parametrize("where", ["_write_active", "connect_event"])
def test_a_key_kept_but_not_made_whole_is_ended_and_its_account_deleted(world, where):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.tick()
    setattr(si, where, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    runner.replies[runner.creates[-1]] = (4242, KEY)
    acc.tick()
    assert not keys.has(GID) and runner.deletes == [TP] and acc._index() == {}


def test_ending_ends_any_key_still_kept(world):
    acc, keys, si, runner, clock, _ = world
    made(world)
    idx = acc._index()
    idx[GID] = dict(idx[GID], state="ending")
    acc._put(idx)
    acc.tick()
    assert not keys.has(GID) and runner.deletes == [TP] and acc._index() == {}


def test_the_hour_ends_key_and_account(world):
    acc, keys, si, runner, clock, _ = world
    made(world)
    clock.t += e2e.TTL - 1
    acc.tick()
    assert keys.has(GID) and runner.deletes == []
    clock.t += 1
    acc.tick()
    assert not keys.has(GID)
    assert runner.deletes == [TP]
    assert acc._index() == {}


def test_the_followers_end_deletes_the_account(world):
    acc, keys, si, runner, clock, _ = world
    made(world)
    keys.end(GID, why="expired")                                         # Grant expired, revoked or gone
    acc.tick()
    assert runner.deletes == [TP] and acc._index() == {}


def test_delete_button_ends_the_key_at_once(world):
    acc, keys, si, runner, clock, _ = world
    made(world)
    assert acc.start(GID, HUMAN, {"owner": OWNER, "end": True}) == {"status": "ended", "connection_id": GID}
    assert not keys.has(GID)
    with pytest.raises(Refused):
        keys.get(GID, CONN)
    acc.tick()
    assert runner.deletes == [TP] and acc._index() == {}


def test_end_by_someone_else_is_refused(world):
    acc, keys, *_ = world
    made(world)
    with pytest.raises(Refused) as r:
        acc.start(GID, {"role": "human", "actor": OWNER}, {"owner": OWNER, "end": True})
    assert r.value.reason == "grant_missing"
    assert keys.has(GID)


def test_a_reply_after_the_end_is_deleted_never_kept(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.tick()
    acc.start(GID, HUMAN, {"owner": OWNER, "end": True})
    runner.replies[runner.creates[-1]] = (77, KEY)
    acc.tick()
    assert not keys.has(GID) and si.active == [] and si.events == []
    assert runner.deletes == [TP] and acc._index() == {}


def test_a_reply_the_grant_no_longer_takes_is_deleted(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.tick()
    si.refuse = "grant_inactive"
    runner.replies[runner.creates[-1]] = (78, KEY)
    acc.tick()
    assert not keys.has(GID) and runner.deletes == [TP] and acc._index() == {}


def test_no_answer_asks_once_then_deletes_what_comes_late(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.tick()
    clock.t += e2e.REPLY_SECONDS - 1
    acc.tick()
    assert runner.deletes == [] and acc._index()[GID]["state"] == "waiting"
    clock.t += 1
    acc.tick()
    assert len(runner.creates) == 1 and runner.deletes == [TP] and acc._index() == {}
    assert e2e.REPLY_SECONDS < 600                                     # inside the runner's own 10 minutes


def test_a_retried_ask_keeps_its_request_id(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    runner.create_fails = True
    acc.tick()
    rid = acc._index()[GID]["nonce"]
    assert rid and acc._index()[GID]["state"] == "asking"
    runner.create_fails = False
    acc.tick()
    assert runner.creates == [rid] and acc._index()[GID]["state"] == "waiting"


def test_an_ask_not_taken_is_given_up_with_nothing_to_delete(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    runner.create_refused = True
    acc.tick()
    assert runner.deletes == [] and acc._index() == {}


def test_a_refusal_deletes_what_was_made(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.tick()
    runner.replies[runner.creates[-1]] = Refused("e2e_runner_refused")
    acc.tick()
    assert not keys.has(GID) and si.active == [] and runner.deletes == [TP] and acc._index() == {}


def test_a_bad_reply_keeps_nothing(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.tick()
    runner.replies[runner.creates[-1]] = ("not-an-id", KEY)
    acc.tick()
    assert not keys.has(GID) and si.active == [] and runner.deletes == [TP] and acc._index() == {}


def test_an_end_after_an_ask_that_may_have_gone_out_deletes(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    runner.create_fails = True
    acc.tick()                                                           # the ask may or may not have reached the runner
    acc.start(GID, HUMAN, {"owner": OWNER, "end": True})
    acc.tick()
    assert runner.deletes == [TP] and acc._index() == {}


def test_an_end_before_any_ask_needs_no_delete(world):
    acc, keys, si, runner, clock, _ = world
    acc.start(GID, HUMAN, {"owner": OWNER})
    acc.start(GID, HUMAN, {"owner": OWNER, "end": True})
    acc.tick()
    assert runner.creates == [] and runner.deletes == [] and acc._index() == {}


def test_a_refused_delete_is_left_to_the_runners_sweep(world):
    acc, keys, si, runner, clock, _ = world
    made(world)
    runner.ask_delete = lambda rid, person: (_ for _ in ()).throw(Refused("e2e_runner_refused"))
    acc.start(GID, HUMAN, {"owner": OWNER, "end": True})
    acc.tick()
    assert acc._index() == {}


def test_from_env_is_off_or_whole():
    class D:
        sign_in, keys, grants = object(), object(), object()
    assert e2e.from_env(FakeBroker(), {}, D()) is None
    left = FakeBroker()
    left.store.put(e2e.INDEX, {"grants": {GID: {"person": TP, "state": "kept"}}})
    guard = e2e.from_env(left, {}, D())                                  # off, but an e2e Grant is still kept: the guard holds
    assert guard is not None and guard.runner is None
    with pytest.raises(Refused):
        guard.guard({"call": "account.checkout", "grant": GID})
    with pytest.raises(Refused) as r:
        guard.start(GID, HUMAN, {"owner": OWNER})
    assert r.value.reason == "e2e_off"
    with pytest.raises(ValueError):
        e2e.from_env(FakeBroker(), {"VEXA_BROKER_E2E_OWNER": OWNER}, D())
    with pytest.raises(ValueError):
        e2e.from_env(FakeBroker(), {"VEXA_BROKER_E2E_OWNER": "owner", "VEXA_BROKER_E2E_CONNECTION": CONN}, D())
