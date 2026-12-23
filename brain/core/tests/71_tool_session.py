"""tool_session (core/sql/60-tool-session.sql, schema step 49): an agent's session on the tool endpoint and the node open in it.
Each caller reaches only its own sessions through the three functions (another caller's id answers as missing), only a node the
caller may see can be open, and core_erase_self forgets the erased caller's sessions and every session that has one of the
erased nodes open, while a session that has nothing erased open stays."""
import json
from lib import *

su, app = fresh_db("core_tool_session"); w = World("core_tool_session", su, app); C = Checks()
ANA = w.person(9701, "ana"); BEN = w.person(9702, "ben"); CY = w.person(9703, "cy")


def mk(who, body):
    return w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]


def new_session(who):
    return w.run(who, "SELECT core_tool_session_new()::text")[0][0]


def open_in(who, session, node):
    return w.run(who, "SELECT core_tool_session_open(%s, %s)", (session, node))[0][0]


def open_of(who, session):
    return [row[0] and str(row[0]) for row in w.run(who, "SELECT open_node FROM core_tool_session_of(%s)", (session,))]


SOLE = mk(ANA, {"kind": "Card", "title": "only ana's"})          # erased with ana: she is its only changer
SHARED = mk(ANA, {"kind": "Card", "title": "shared"})            # kept: ben may change it too
HIDDEN = mk(CY, {"kind": "Card", "title": "cy's"})
for node in (SOLE, SHARED):
    w.link(ANA, BEN, node, SEE)
w.link(ANA, BEN, SHARED, CHANGE)

# ── the three functions answer only for the caller's own sessions ────────────────────────────────────────────────────────
ana_session = new_session(ANA)
C.add("a new session has nothing open", open_of(ANA, ana_session) == [None], open_of(ANA, ana_session))
C.add("another caller's session answers as missing", open_of(BEN, ana_session) == [], open_of(BEN, ana_session))
C.add("another caller cannot open a node in it", open_in(BEN, ana_session, SHARED) is False)
C.add("its caller opens a node it may see", open_in(ANA, ana_session, SOLE) is True and open_of(ANA, ana_session) == [SOLE])
refused = w.act(ANA, "SELECT core_tool_session_open(%s, %s)", (ana_session, HIDDEN))
C.add("a node the caller may not see cannot be open (42501, as not found)", refused.startswith("refused"), refused)
C.add("nobody reads the table directly", w.act(ANA, "SELECT * FROM tool_session").startswith("refused")
      or w.act(ANA, "SELECT * FROM tool_session") == "nothing", w.act(ANA, "SELECT * FROM tool_session"))

# ── erase forgets the sessions it would leave pointing at nothing ────────────────────────────────────────────────────────
ben_on_sole, ben_on_shared, ben_nothing = new_session(BEN), new_session(BEN), new_session(BEN)
open_in(BEN, ben_on_sole, SOLE)
open_in(BEN, ben_on_shared, SHARED)
ana_second = new_session(ANA)
open_in(ANA, ana_second, SHARED)
w.run(ANA, "SELECT core_erase_self(%s)", ("hash-tool-session",))
left = {str(row[0]) for row in w.rows("SELECT id FROM tool_session")}
C.add("erase: the sole-owned node is gone", w.one("SELECT count(*) FROM node WHERE id = %s", (SOLE,)) == 0)
C.add("erase: every session of the erased caller is gone", ana_session not in left and ana_second not in left, left)
C.add("erase: another caller's session with an erased node open is gone", ben_on_sole not in left, left)
C.add("erase: another caller's session with a kept node open stays, still open on it",
      ben_on_shared in left and open_of(BEN, ben_on_shared) == [SHARED], open_of(BEN, ben_on_shared))
C.add("erase: another caller's session with nothing open stays", ben_nothing in left and open_of(BEN, ben_nothing) == [None])

finish("71_tool_session", C, "tool sessions: own only, visible nodes only, erase forgets what it empties")
