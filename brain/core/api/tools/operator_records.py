"""Which of the operator's records a tool without the operator's vouch may touch, when the caller names them."""

import json
import uuid

from core.api.records import search
from core.api.request import transaction

# What decides how the brain works or who gets in: no such tool changes one, also when its package says the kind is its own.
DECIDES = search.CORE_KINDS | frozenset(search.PACKAGE_RECORDS) | {"PersonIdentity", "Credential", "Invites", "SigninPairs", "Grant", "Connection",
                                                                   "Audience", "Mapping", "Limits"}
FILED = " AND l.kind = 5 AND (l.until IS NULL OR l.until > now())"


def body_of(text):
    """a body as an object, or {} when it is none"""
    try: body = json.loads(text)
    except (ValueError, TypeError): return {}
    return body if isinstance(body, dict) else {}


def kind_in(text):
    """the kind of a body as text, or None when it has none"""
    kind = body_of(text).get("kind")
    return kind if isinstance(kind, str) and kind else None


def closed(me, tool, ids, pointed=()):
    """of ids, those that the tool may not touch: last written by a member of the operator's group, and not open. A member is a person too, and
    their own notes are not the operator's word, so two things are open, of what a person wrote and no release brought (by_a_person):
      to point at it: any record. pointed: the ids the call only links to, from a new record or from one that it may change; nothing on them changes;
      to change it: a record of a kind that the tool's own package declares. Every other kind is closed, one that comes later too.
    The caller's rights are checked apart from this, by the database, at every step"""
    with transaction.tx(me) as c:
        rows = c.execute("SELECT n.id::text, n.by::text FROM node n WHERE n.id = ANY (%s::uuid[]) AND core_operator_member(n.by)", (list(ids),)).fetchall()
    if not rows: return set()
    writers = {}
    for node, by in rows: writers.setdefault(by, []).append(node)
    own, still = own_kinds(me, tool), set()
    for by, nodes in writers.items(): still |= {n for n, kind in by_a_person(by, nodes).items() if n in pointed or kind in own}
    return {node for node, _ in rows} - still


def own_kinds(me, tool):
    """the kinds that the tool's own package declares: those its Setup lists, but the ones in DECIDES. None for a tool in no Setup"""
    try: tool = str(uuid.UUID(tool))
    except (ValueError, TypeError, AttributeError): return set()
    with transaction.tx(me) as c:
        rows = c.execute("SELECT n.body FROM link l JOIN node n ON n.id = l.dst WHERE l.src = %s" + FILED, (tool,)).fetchall()
    listed = [body.get("kinds") for body in (body_of(text) for text, in rows) if body.get("kind") == "Setup"]
    return {k for kinds in listed if isinstance(kinds, list) for k in kinds if isinstance(k, str)} - DECIDES


def by_a_person(by, nodes):
    """{id: kind} of those of nodes, all last written by `by`, that a person wrote for themself: `by` is a Person, the record has a kind, and no
    Setup holds it, as it holds what a release brought. Read as the writer, who sees where a record of theirs is filed; a record or a place
    that the writer does not see is left out"""
    with transaction.tx(by) as c:
        who = c.execute("SELECT body FROM node WHERE id = %s", (by,)).fetchone()
        if who is None or kind_in(who[0]) != "Person": return {}
        kinds = {r[0]: kind_in(r[1]) for r in c.execute("SELECT id::text, body FROM node WHERE id = ANY (%s::uuid[])", (nodes,)).fetchall()}
        filed = c.execute("SELECT l.src::text, n.body FROM link l LEFT JOIN node n ON n.id = l.dst WHERE l.src = ANY (%s::uuid[])" + FILED, (nodes,)).fetchall()
    held = {src for src, body in filed if kind_in(body) in (None, "Setup")}
    return {n: k for n, k in kinds.items() if k is not None and n not in held}
