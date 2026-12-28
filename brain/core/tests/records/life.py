"""A record's head follows its history: its kind, size and position, an end and its undo, an edit by a second hand, a statement by
another, the day of its last use; only those who may change the record set what people set on it, and only those who may see it read
it. Its hands are asked of its facts. The head then agrees with the history, and the rebuild puts right one that does not."""
import json
from lib import *

w = World("core_life"); C = Checks()
A, B, E = w.person(9871, "maker"), w.person(9872, "a second hand"), w.person(9873, "a stranger")
new = lambda who, **k: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(dict(k, kind="Card")),))[0][0]
now = lambda who, n: (w.run(who, "SELECT state, pinned, checked_at IS NOT NULL, holds_until, replaced_by::text FROM core_now_of(%s)", ([n],)) or [None])[0]
row = lambda n: w.rows("SELECT state, edits, kind FROM node_now WHERE node = %s", (n,))[0]
def hands(n):
    """{hand: (made, edits, caused, said)} from core_hand_acts"""
    out = {}
    for by, act, caused in w.rows("SELECT by, act, caused FROM core_hand_acts(%s)", (n,)):
        m, e, c, s_ = out.get(str(by), (False, 0, 0, 0))
        out[str(by)] = (m or act == "made", e + (act == "edit"), c + (act == "edit" and caused), s_ + (act == "said"))
    return out
edit = lambda who, n, body: w.run(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps(body), n))

# 1 the state and the hands follow the history
P = new(A, name="plan"); w.link(A, B, P, CHANGE)
C.add("1 a new record is live, of its kind, edited never, and its maker's is the one hand", row(P) == (1, 0, "Card") and hands(P) == {A: (True, 0, 0, 0)}, (row(P), hands(P)))
edit(A, P, {"kind": "Card", "v": 2})
C.add("1 an edit by its maker counts on the maker's row", row(P)[1] == 1 and hands(P) == {A: (True, 1, 0, 0)}, hands(P))
edit(B, P, {"kind": "Note", "v": 3})
C.add("1 an edit by a second hand is a row of that hand, and the kind follows the body", row(P)[1:3] == (2, "Note") and hands(P)[B] == (False, 1, 0, 0), (row(P), hands(P)))
w.run(B, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": \"seen\"}', 'plain')", (P,))
C.add("1 a statement counts on its hand's row", hands(P)[B] == (False, 1, 0, 1), hands(P))
w.run(A, "SELECT core_end(%s, 'done')", (P,))
C.add("1 an end makes it ended", row(P)[0] == 4 and now(A, P)[0] == 4, row(P))
w.run(A, "SELECT core_unend(%s, 'needed')", (P,))
C.add("1 bringing it back makes it live", row(P)[0] == 1 and now(A, P)[0] == 1, row(P))
C.add("1 the head agrees with the history", w.one("SELECT core_node_now_check()") == 0)
C.add("1 the head holds the body's size, time and position", w.rows("SELECT w.bytes = octet_length(n.body) AND w.at = n.at AND w.seq = n.seq"
      " FROM node_now w JOIN node n ON n.id = w.node WHERE w.node = %s", (P,)) == [(True,)])
C.add("1 an edit is a use today", w.one("SELECT used_on = current_date FROM node_now WHERE node = %s", (P,)))

# 2 the doors ask the right to change; the answer only to who may see
Q = new(A, name="next")
C.add("2 a pin by somebody without the right to change is refused", w.act(E, "SELECT core_pin(%s, true)", (P,)).startswith("refused"))
for sql, a in (("SELECT core_pin(%s, true)", (P,)), ("SELECT core_checked(%s)", (P,)), ("SELECT core_holds_until(%s, '2030-01-01Z')", (P,))):
    w.run(B, sql, a)
C.add("2 a record is not its own replacement", w.act(A, "SELECT core_replaced_by(%s, %s)", (P, P)).startswith("refused"))
C.add("2 a replacement the caller may not see is refused", w.act(B, "SELECT core_replaced_by(%s, %s)", (P, Q)).startswith("refused"))
w.run(A, "SELECT core_replaced_by(%s, %s)", (P, Q))
got = now(A, P)
C.add("2 the answer carries what was set", got[1] is True and got[2] is True and got[3] is not None and got[4] == Q, got)
C.add("2 a replacement the reader may not see is left out of its answer", now(B, P)[4] is None, now(B, P))
C.add("2 one who may not see the record reads nothing of it", now(E, P) is None)
C.add("2 the application reads no row of the table itself", w.act(A, "SELECT 1 FROM node_now LIMIT 1").startswith("refused"))
C.add("2 nor any door it was not given", w.act(A, "SELECT core_may_change_or_raise(%s)", (P,)).startswith("refused")
      and w.act(A, "SELECT * FROM core_hand_acts(%s)", (P,)).startswith("refused"))
C.add("2 the table agrees with the history", w.one("SELECT core_node_now_check()") == 0)

# 3 a head that says something else is counted, and the rebuild puts it right; what people set stays
w.run_owner(A, "UPDATE node_now SET kind = 'Wrong', bytes = 0 WHERE node = %s", (P,))
C.add("3 a wrong head is counted", w.one("SELECT core_node_now_check()") == 1)
w.run_owner(A, "SELECT core_node_now_rebuild()")
C.add("3 the rebuild puts it right, and what people set stays", w.one("SELECT core_node_now_check()") == 0 and now(B, P)[1] is True)
finish("life", C, "a record's head follows its history")
