"""Which of the operator's records a tool without the operator's vouch may touch, when the caller names them."""

import json

from core.api.records import search
from core.api.request import transaction

# What decides how the brain works or who gets in. A record with no kind counts as one of these.
DECIDES = search.CORE_KINDS | frozenset(search.PACKAGE_RECORDS) | {"PersonIdentity", "Credential", "Invites", "SigninPairs", "Grant", "Connection"}


def kind_in(text):
    """the kind of a body as text, or None when it has none"""
    try: body = json.loads(text)
    except (ValueError, TypeError): return None
    kind = body.get("kind") if isinstance(body, dict) else None
    return kind if isinstance(kind, str) and kind else None


def closed(me, ids, pointed=()):
    """of ids, those that such a tool may not touch: last written by a member of the operator's group, and not a plain record that a person
    wrote. A member is a person too, and their own notes are not the operator's word. pointed: the ids the call only links a new record of its
    own to; there a Person is plain too, since a letter names its contact and nothing on the contact changes. The caller's rights are checked
    apart from this, by the database, at every step"""
    with transaction.tx(me) as c:
        rows = c.execute("SELECT n.id::text, n.by::text FROM node n WHERE n.id = ANY (%s::uuid[]) AND core_operator_member(n.by)", (list(ids),)).fetchall()
    writers = {}
    for node, by in rows: writers.setdefault(by, []).append(node)
    shut = set()
    for by, nodes in writers.items(): shut |= set(nodes) - plain(by, nodes, pointed)
    return shut


def plain(by, nodes, pointed):
    """of nodes, all last written by `by`, the plain records of a person: `by` is a Person, the kind decides nothing, and no Setup holds the
    record, as it holds what a release brought. Read as the writer, who sees where a record of theirs is filed; what the writer does not
    see is not taken for plain"""
    with transaction.tx(by) as c:
        who = c.execute("SELECT body FROM node WHERE id = %s", (by,)).fetchone()
        if who is None or kind_in(who[0]) != "Person": return set()
        kinds = {r[0]: kind_in(r[1]) for r in c.execute("SELECT id::text, body FROM node WHERE id = ANY (%s::uuid[])", (nodes,)).fetchall()}
        filed = c.execute("SELECT l.src::text, n.body FROM link l LEFT JOIN node n ON n.id = l.dst"
                          " WHERE l.src = ANY (%s::uuid[]) AND l.kind = 5 AND (l.until IS NULL OR l.until > now())", (nodes,)).fetchall()
    held = {src for src, body in filed if kind_in(body) in (None, "Setup")}
    return {n for n, k in kinds.items() if k is not None and (k not in DECIDES or k == "Person" and n in pointed) and n not in held}
