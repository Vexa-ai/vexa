"""An erase holds the locks of every connection the person has when it ends: one set up while it waited for a lock is
listed again, locked and erased with the rest."""
import threading
import time

from vexa_broker.broker import Broker

OWNER = "user:erased"
ERASE = "/api/connections/erase"


def _live(stored_row, ready, store):
    cid = stored_row("google_calendar", actor=OWNER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": {"access_token": "A", "refresh_token": "R", "expires_at": 0}})
    return cid


def _status(broker, cid):
    return broker.sql("SELECT status FROM connections WHERE id=?", (cid,), one=True)["status"]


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
    assert _status(broker, first) == "deleted" and _status(broker, late[0]) == "deleted"
    assert store.get(late[0]) is None


def test_an_erase_of_a_person_with_nothing_ends_nothing(signed):
    assert signed("human", "POST", ERASE, {}, actor=OWNER).json() == {"ended": 0}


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
