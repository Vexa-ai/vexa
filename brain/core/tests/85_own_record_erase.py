"""85 · a person's own service record (Connections 1.1.0 KeyConnection) is read by the broker through a `see` link the person gives it,
and goes with the person's erase. That is what lets the broker's follower destroy the key: the record gone is the key gone.
A `change` link for the broker (as a Grant has) would keep the record past the erase: core_erase_self takes only what the person
alone may change. So the person's record gives the broker `see`, never `change`, and it is filed in nothing.
Both erase doors run core_erase_self as the person (doors.erase_signed, and signin.test_delete for a test account), so this one
function is both paths."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_own_record")
P = person(w, 2, "P (connects a service)")
B = person(w, 3, "the broker's identity")
A = person(w, 4, "A (runs P's team)")
M = person(w, 5, "M (in P's team)")
G = group(w, A, "P's team")
w.join(A, M, G)
w.join(A, P, G)

body = {"kind": "KeyConnection", "service": "Example", "host": "api.example.com", "why": "a test", "key_hint": "a read key",
        "key_in": "bearer", "calls": {"list": {"path": "/v1/items", "reads": "items"}}, "check": {"call": "list"}}
SEES = "SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 2 AND (until IS NULL OR until > now()))"   # own_keys.broker_sees
R = new(w, P, body)
C.add("own_keys.broker_sees, as P: not yet", w.run(P, SEES, (B, R))[0][0] is False)
C.add("before the yes, the broker cannot see the record", w.run(B, "SELECT core_may_see(%s)", (R,))[0][0] is False)
w.link(P, B, R, SEE)                                                  # the yes, as the core's page writes it as P
C.add("own_keys.broker_sees, as P: yes, so a failed re-connect leaves it", w.run(P, SEES, (B, R))[0][0] is True)
C.add("after the yes, the broker sees the record", w.run(B, "SELECT core_may_see(%s)", (R,))[0][0] is True)
C.add("and may not change it", w.run(B, "SELECT core_may_change(%s)", (R,))[0][0] is False)
w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (R, J({"kind": "grant", "state": "revoked"}), "test"))
C.add("the broker reads P's revoked fact on it",
      w.run(B, "SELECT count(*) FROM fact WHERE node = %s AND body->>'state' = 'revoked'", (R,))[0][0] == 1)

C.add("before sharing, P's team-mate cannot see it", w.run(M, "SELECT core_may_see(%s)", (R,))[0][0] is False)
w.link(P, G, R, SEE)                                                  # "My team", as the page writes it
C.add("shared with the team, the team-mate sees it", w.run(M, "SELECT core_may_see(%s)", (R,))[0][0] is True)
C.add("and may not change it", w.run(M, "SELECT core_may_change(%s)", (R,))[0][0] is False)

R2 = new(w, P, dict(body, service="Held"))
w.link(P, B, R2, CHANGE)                                              # the Grant's way, shown here only to say why not
st, rc = erase(w, P)
C.add("the erase ran", st == "done", (st, rc))
C.add("the record given `see` went with the erase", w.one("SELECT count(*) FROM node WHERE id = %s", (R,)) == 0)
C.add("its facts went too", w.one("SELECT count(*) FROM fact WHERE node = %s", (R,)) == 0)
C.add("a record giving the broker `change` would have stayed (why the yes gives `see`)",
      w.one("SELECT count(*) FROM node WHERE id = %s", (R2,)) == 1)
numbers.update(record_after=w.one("SELECT count(*) FROM node WHERE id = %s", (R,)))

finish("85_own_record_erase", C, "a person's own service record: the broker reads it by `see`, and it goes with the erase", numbers,
       "one fresh database; P's acts through core_app")
