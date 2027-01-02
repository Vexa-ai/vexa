"""An erase holds the locks of every connection the person has when it ends: one set up while it waited for a lock is
listed again, locked and erased with the rest. Their hooks end with them."""
import threading
import time

from vexa_broker.broker import Broker
from test_hooks import hook, vexa_event, vexa_headers  # noqa: F401 (hook: the fixture)

OWNER = "user:erased"
ERASE = "/api/connections/erase"


def _live(stored_row, ready, store):
    cid = stored_row("google_calendar", actor=OWNER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": {"access_token": "A", "refresh_token": "R", "expires_at": 0}})
    return cid


def _status(broker, cid):
    """None: no row of it is left"""
    return (broker.sql("SELECT status FROM connections WHERE id=?", (cid,), one=True) or {}).get("status")


def test_a_consent_that_ends_while_the_erase_waits_is_erased_too(signed, broker, stored_row, ready, store, monkeypatch):
    first = _live(stored_row, ready, store)
    late, holding, consent = [], threading.Event(), []
    taken = Broker.connection_lock

    def finish(cid):
        """a consent of the same person, past its checks: it holds its connection's lock and stores its grant at the end"""
        with taken(broker, cid):
            holding.set()
            time.sleep(0.3)
            with broker.lock:
                store.put(cid, {"owner": OWNER, "value": {"access_token": "B", "refresh_token": "S", "expires_at": 0}})
                broker.sql("UPDATE connections SET status='ready', version=1 WHERE id=?", (cid,))

    def lock(self, cid):
        if not late:                      # while the erase takes its first lock, the person is finishing another consent
            late.append(stored_row("google_calendar", actor=OWNER))
            consent.append(threading.Thread(target=finish, args=(late[0],)))
            consent[0].start()
            assert holding.wait(5)
        return taken(self, cid)

    monkeypatch.setattr(Broker, "connection_lock", lock)
    answer = signed("human", "POST", ERASE, {}, actor=OWNER)
    consent[0].join(5)
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"ended": 2}
    assert _status(broker, first) is None and _status(broker, late[0]) is None
    assert store.get(late[0]) is None


def test_an_erase_of_a_person_with_nothing_ends_nothing(signed):
    assert signed("human", "POST", ERASE, {}, actor=OWNER).json() == {"ended": 0}


def test_an_erase_ends_every_hook_of_the_person_and_no_other(client, signed, broker, store, hook):  # noqa: F811
    first, second, other = hook(actor=OWNER), hook(actor=OWNER), hook(actor="user:stays")

    def send(to):
        return client.post(to["path"], content=vexa_event(), headers=vexa_headers(to["secret"], vexa_event())).status_code

    assert [send(first), send(second), send(other)] == [200, 200, 200]
    assert signed("human", "POST", ERASE, {}, actor=OWNER).json() == {"ended": 0}      # it counts connections
    assert [send(first), send(second), send(other)] == [404, 404, 200]
    assert [path for path in store.rows if path.startswith("hooks/")] == ["hooks/" + other["hook_id"]]
    assert {row["hook"] for row in broker.sql("SELECT hook FROM hook_events", rows=True)} == {other["hook_id"]}


def test_an_erase_leaves_no_row_of_the_person_and_every_row_of_others(signed, broker, stored_row, ready, store, hook):  # noqa: F811
    _live(stored_row, ready, store)
    before = stored_row("google_calendar", actor=OWNER)
    broker.sql("UPDATE connections SET status='deleted' WHERE id=?", (before,))
    others = stored_row("google_calendar", actor="user:stays")
    broker.sql("UPDATE connections SET account='person@example.test'")
    hook(actor=OWNER), hook(actor="user:stays")
    assert signed("human", "POST", ERASE, {}, actor=OWNER).json() == {"ended": 1}
    assert [row["id"] for row in broker.sql("SELECT id FROM connections", rows=True)] == [others]
    assert [row["actor"] for row in broker.sql("SELECT actor FROM hooks", rows=True)] == ["user:stays"]


def test_an_erase_whose_connections_keep_appearing_ends_and_says_so(signed, broker, stored_row, ready, store,
                                                                     monkeypatch, capsys):
    first = _live(stored_row, ready, store)
    taken = Broker.connection_lock
    made = []

    def lock(self, cid):
        made.append(_live(stored_row, ready, store))   # each lock taken, the person sets up one more
        return taken(self, cid)

    monkeypatch.setattr(Broker, "connection_lock", lock)
    capsys.readouterr()
    answer = signed("human", "POST", ERASE, {}, actor=OWNER)
    assert answer.status_code == 503 and "nothing was ended" in answer.json()["detail"]
    assert '"still_changing"' in capsys.readouterr().out
    assert _status(broker, first) == "ready" and all(_status(broker, cid) == "ready" for cid in made)
