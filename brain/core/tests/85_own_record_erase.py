"""85 · a person's own service record (Connections 1.1.0 KeyConnection) is read by the broker through a `see` link the person gives it,
and goes with the person's erase. That is what lets the broker's follower destroy the key: the record gone is the key gone.
core_erase_self (core/sql/60-tool-session.sql, step 110) takes what is the person's alone. The broker is the identity the core setting
broker_identity names: a machine, so its `see`, or the `change` a Grant gives it, does not keep the record. A record the person also
shared with a team is someone else's to see as well: it stays, with no link to the person left on it.
Both erase doors run core_erase_self as the person (doors.erase_signed, and signin.test_delete for a test account), so this one
function is both paths."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_own_record")
P = person(w, 2, "P (connects a service)")
B = person(w, 3, "the broker's identity")
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('broker_identity', %s::jsonb) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(B),))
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

T = new(w, P, dict(body, service="Shared")); w.link(P, B, T, SEE)
C.add("before sharing, P's team-mate cannot see it", w.run(M, "SELECT core_may_see(%s)", (T,))[0][0] is False)
w.link(P, G, T, SEE)                                                  # "My team", as the page writes it
C.add("shared with the team, the team-mate sees it", w.run(M, "SELECT core_may_see(%s)", (T,))[0][0] is True)
C.add("and may not change it", w.run(M, "SELECT core_may_change(%s)", (T,))[0][0] is False)

R2 = new(w, P, dict(body, service="Held"))
w.link(P, B, R2, CHANGE)                                              # the Grant's way
O = new(w, P, dict(body, service="Someone's")); w.link(P, M, O, SEE)  # `see` for an identity that is no machine
st, rc = erase(w, P)
left = lambda n: w.one("SELECT count(*) FROM node WHERE id = %s", (n,))
C.add("the erase ran", st == "done", (st, rc))
C.add("the record given `see` went with the erase", left(R) == 0)
C.add("its facts went too", w.one("SELECT count(*) FROM fact WHERE node = %s", (R,)) == 0)
C.add("a record giving the broker `change` went too, as a Grant does", left(R2) == 0)
C.add("the record shared with the team, and the one another person sees, stay", (left(T), left(O)) == (1, 1), (left(T), left(O)))
C.add("with no link to the erased person on them", w.one("SELECT count(*) FROM link WHERE src = %s AND dst = ANY (%s)", (P, [T, O])) == 0)
numbers.update(record_after=w.one("SELECT count(*) FROM node WHERE id = %s", (R,)))

finish("85_own_record_erase", C, "a person's own service record: the broker reads it by `see`, and it goes with the erase", numbers,
       "one fresh database; P's acts through core_app")
