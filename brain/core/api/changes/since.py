"""Changes in order."""

from core.api.changes.wait import wait_for_change
from core.api.keys.encrypted import decrypt_for, encrypt_for
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

HOLDS = 365 * 86400         # seconds a place opens. Whether what came after it is still there, the database says
MOST = 1000                 # changes in one answer, and Nodes in one question: more would hold the write open for long
READ_ON = 20                # pages read for one answer when most in them is not for this caller. Then others have their turn


def changes_since(caller, place, nodes=None, most=100) -> dict:
    """* What is new of what the caller sees, the oldest first. Without a place it begins now. A place too old says: read all again.

    -> `changes`; `place`, where to go on; `more`, the answer is full, so ask again at once; `all_again`. Of what this caller may not see nothing is
    said, not even that there is some."""
    return _answer(caller, place, nodes, most)[0]


def _answer(caller, place, nodes, most):
    """And whether all there is was looked through."""
    if nodes is not None and len(nodes) > MOST: raise Refusal(400, "invalid", "At most %d Nodes at once." % MOST)
    after = None if place is None else _opened(caller, place, nodes)
    found = []
    with as_caller(caller) as base:
        for _ in range(READ_ON):
            *seen, end = base.execute("SELECT number, id, node, body, source, by, at, more, lost FROM core_changes(%s, %s::uuid[], %s)",
                                      (after, nodes, most - len(found)))
            found += seen
            after = end.number
            if len(found) >= most or end.lost or not end.more: break
    changes = [{"id": one.id, "node": one.node, "body": one.body, "source": one.source, "by": one.by, "at": one.at.isoformat()} for one in found]
    return {"changes": changes, "place": _closed(caller, after, nodes), "more": len(found) >= most, "all_again": bool(end.lost)}, not end.more


def next_changes(caller, place, nodes, most, seconds):
    """* The same, and when there is nothing yet, it waits so long for it. That a change came which the caller may not see is not said:
    the answer is then empty, at the end of the wait. -> Waits"""
    at = {"place": place}

    def look():
        found, all_read = _answer(caller, at["place"], nodes, most)
        at["place"] = found["place"]
        if found["changes"] or found["all_again"]: return found
        if not all_read: waits.wake()               # it reads on at its next turn
        return None
    waits = wait_for_change(nodes, seconds, look)
    return waits.then(lambda found: found or {"changes": [], "place": at["place"], "more": False, "all_again": False})


def _closed(caller, number, nodes):
    return encrypt_for(_whose(caller, nodes), "changes", {"after": number}, HOLDS)


def _opened(caller, place, nodes): return decrypt_for(_whose(caller, nodes), "changes", place)["after"]


def _whose(caller, nodes):
    """In which Group they work now is left out: the changes are the same ones."""
    return [caller.account, caller.acts_for, nodes and sorted(nodes)]
