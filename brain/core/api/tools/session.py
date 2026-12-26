"""Which declared tools an agent is offered, given the node it has open in its session.

The idea in one paragraph
-------------------------
An agent talks to the tool endpoint inside a session (the id the endpoint hands out when the agent starts). The session
remembers one node: the one the agent has open. A declared tool may say four things about itself: `on` (a kind name:
it is offered only while a node of that kind is open; "Node" means any open node), `when` (conditions on the open node,
in the automation grammar), `needs_change` (offered only if the agent may change the open node) and `opens` (after a
call, the node it returned is the one open). A tool that says none of them is offered whatever is open. A tool with `on`
may also say `like_open`: input names, each of which must name another node of the open node's kind when the tool
runs; it never changes which tools are offered. A tool's calls either all read (reads.READ_OPS) or all write; the read ones answer
what the core's own calls of the same names answer, through the same functions. The
session lives in the database, so a restart or another replica keeps the open node.

This file has the session's own reads and writes. offer.py has what a tool declares (Offer), what is open (OpenNode) and
whether the one fits the other (failed_check); problems.py has what a tool may declare at all (problems_in_tool).
The tool endpoint calls them; nothing here lists or runs a tool on its own.
"""

import json

from core.api.request import errors
from core.api.request import transaction
from core.api.tools import offer

KNOWN_SESSIONS_MAX = 100000
LEASES = ("take", "end")                    # lease: "take" leases the record the tool's first step answers; "end" clears it
SESSION_HEADER = "Mcp-Session-Id"           # the header the protocol (2025-06-18) names for the session id


# ── The session: one per agent connection, kept in the database ───────────────────────────────────────────────────────

_known_sessions: dict = {}           # session id -> its caller; a session's caller never moves, so this is safe to keep


def new_session(me):
    """Start a session for the caller; its id goes back to the client in the session header."""
    with transaction.tx(me) as c:
        session_id = str(c.execute("SELECT core_tool_session_new()").fetchone()[0])
    remember(session_id, me)
    return session_id


def check_session(me, session_id):
    """Refuse (404, as a missing one) a session id that is not this caller's.
    A session's owner is read once per process."""
    try:
        session_id = str(transaction.U(session_id, "session"))
    except errors.Fail as exc:
        raise errors.Fail(404, "no such session: initialize again", reason="not_found") from exc
    owner = _known_sessions.get(session_id)
    if owner is None:
        with transaction.tx(me) as c:
            found = c.execute("SELECT 1 FROM core_tool_session_of(%s)", (session_id,)).fetchone()
        if found:
            remember(session_id, me)
            owner = str(me)
    if owner != str(me):
        raise errors.Fail(404, "no such session: initialize again", reason="not_found")
    return session_id


def remember(session_id, me):
    if len(_known_sessions) > KNOWN_SESSIONS_MAX:
        _known_sessions.clear()
    _known_sessions[session_id] = str(me)


def forget(session_id):
    _known_sessions.pop(session_id, None)


def open_node_id(me, session_id):
    """The id of the node open in the session, or None (no session, it is gone, or nothing open)."""
    if session_id is None:
        return None
    with transaction.tx(me) as c:
        found = c.execute("SELECT open_node FROM core_tool_session_of(%s)", (session_id,)).fetchone()
    if not found or found[0] is None:
        return None
    return str(found[0])


def open_node_of(me, session_id, fact_kinds=()):
    """The node open in the session as the caller may read it at this moment, or None: no session id, nothing open, or the caller
    may no longer see it (then it counts as nothing open). A session that is gone from the database (idle 30 days, or
    one of more than 1,000) is refused 404, as check_session refuses an unknown one. The session and its node are read
    in one statement: tools/list costs one round trip for it, plus one per fact kind a `when` reads."""
    if session_id is None:
        return None
    with transaction.tx(me) as c:
        found = c.execute(OPEN_NODE_OF_SESSION, (session_id,)).fetchone()
        if not found:
            forget(session_id)
            raise errors.Fail(404, "no such session: initialize again", reason="not_found")
        node_id, node = found
        if node_id is None or node is None:
            return None                              # nothing open, or a node the caller may no longer see
        rev, text, can_change = node
        return open_node_from(c, node_id, rev, text, can_change, fact_kinds=fact_kinds)


# One answer when the session is the caller's (none when it is not, or is gone): the id open in it, and that node's
# [rev, body, may the caller change it], or NULL when nothing is open or the caller may not see it.
OPEN_NODE_OF_SESSION = """SELECT s.open_node,
       (SELECT jsonb_build_array(n.rev, n.body, core_may_change(n.id))
          FROM node n WHERE n.id = s.open_node AND core_may_see(n.id))
  FROM core_tool_session_of(%s) s"""
OPEN_NODE = """SELECT n.id, n.rev, n.body, core_may_change(n.id)
  FROM node n WHERE n.id = %s AND core_may_see(n.id)"""

# The newest fact of one kind on a node, as the caller may read it: the fact table's own access rules (fact_see) decide which
# facts the caller sees, exactly as a REST read of the node's facts. Read newest first along the table's key (node, id),
# so it stops at the first fact of the kind; a node with many newer facts of other kinds costs a longer walk, never a
# wrong answer.
NEWEST_FACT_OF_KIND = """SELECT f.body FROM fact f
  WHERE f.node = %s AND f.body->>'kind' = %s ORDER BY f.id DESC LIMIT 1"""


def read_open_node(c, node_id, fact_kinds=()):
    """Read one node inside the caller's transaction `c`: what a check of `on`, `when` and `needs_change` needs."""
    found = c.execute(OPEN_NODE, (node_id,)).fetchone()
    if not found:
        return None
    return open_node_from(c, *found, fact_kinds=fact_kinds)


def open_node_from(c, node_id, rev, text, can_change, fact_kinds=()):
    """An OpenNode from the node as read, plus the newest fact of each kind a `when` reads (read in the same
    transaction)."""
    body = json.loads(text) if isinstance(text, str) and text.startswith("{") else {}
    body = body if isinstance(body, dict) else {}
    facts = {}
    for kind in sorted(fact_kinds):
        newest = c.execute(NEWEST_FACT_OF_KIND, (str(node_id), kind)).fetchone()
        if newest:
            facts[kind] = newest[0]
    return offer.OpenNode(id=str(node_id), rev=rev, kind=body.get("kind"), body=body, facts=facts,
                    caller_can_change=bool(can_change))


def open_in_session(me, session_id, node_id):
    """Makes this node the one the caller has open in its session."""
    with transaction.tx(me) as c:
        kept = c.execute("SELECT core_tool_session_open(%s, %s)", (session_id, node_id)).fetchone()[0]
    if not kept:
        raise errors.Fail(404, "no such session: initialize again", reason="not_found")


def lease_in_session(me, session_id, job, rev):
    """The caller's session has a lease on job at rev (job None clears it): every fact the session writes while it lasts carries
    {job, rev, session} as its cause (core_tool_session_lease_set). Only a record the caller may change can be leased."""
    with transaction.tx(me) as c:
        kept = c.execute("SELECT core_tool_session_lease_set(%s, %s, %s)", (session_id, job, rev)).fetchone()[0]
    if not kept:
        raise errors.Fail(404, "no such session: initialize again", reason="not_found")


def lease_of(me, session_id):
    """{job, rev} the session has, or None"""
    if session_id is None:
        return None
    with transaction.tx(me) as c:
        found = c.execute("SELECT core_tool_session_lease(%s)", (session_id,)).fetchone()
    return found[0] if found and found[0] else None
