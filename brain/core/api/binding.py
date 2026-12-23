"""binding.py · a signed-in person -> the one record of a service user that is theirs, found by a LINK, never by a key.

Design (the shared design doc on keys, rev 5, its items 3 and 8; 26 Nov 2026). The service user's record is `about` the person
it belongs to. The target shape is: a ServiceUser record is about the Person, and the record links to that ServiceUser.
That ServiceUser record does not exist yet, so this follows the link that exists today: record --about--> Person, and
reads the service's user id from that record's plain field (field(): <service>_user, the service the deployment names). When the ServiceUser record exists, the change is here and only here.

What is deliberately NOT done: no id is ever computed from a person id or from a service user id (no `<service>:<person>`, no
`<service>:<user id>` key): a key anyone can compute is a binding anyone who may write at that key can forge.

A row counts only when (1) the person may see the record (the query runs as the person: core_may_see), (2) the record's current
revision and (3) the link itself were written by a writer the caller's `trusted` accepts. connections passes server.vouches, the
one writer check the core has: the operator (a holder of change on, or a member of, the operator group the settings name) or the
self-held identity of a current sealed automation. The cut-off tool writes as the operator, so its records count; so does
anything an agent writes as the operator (found in a security review): that closes only when the shared design names one
writer identity, and then `trusted` is the one thing to change. The field's writer IS the record's last writer: the core keeps
one writer per revision (node.by, stamped by the database), not one per field, so "who wrote the field" is answered by (2) for
the current value and cannot be answered for an earlier revision here.
Rows that fail (2) or (3) are ignored, never counted, so a stranger's or the person's own record or link cannot bind a person
and cannot lock them out either. Exactly one counted record -> its id; none -> "none"; more than one -> "many" (refused: the
door does not choose between records). And one record is one person's: when the counted record is also `about` another
person by a trusted link, the answer is "shared" (refused for both). A person does not see a link whose other side they may
not see (the walls: link_see needs both sides), so that second read (SQL_TARGETS) runs as the record's own trusted writer, who
needed to see each person to write each link. Not seen by it: a link another trusted writer wrote to a person the record's
writer may not see, and two DIFFERENT records naming the same user id for two persons (a person does not see another's
record). The writer's own key policy (one record per user id) and the serving side's pin are what stop those cases; closing
them here needs a read across the walls, which is a schema step and is not taken.

No policy lives in SQL here and nothing is written: one read, as the person.
"""
import json, re

LINK = "about"                       # the link kind's NAME (resolved to its number by the caller; never a number baked in here)
SERVICE = re.compile(r"[a-z][a-z0-9]{0,31}")


def field(service):
    """the plain field of the service user's record that names the service's user id (today's record): <service>_user"""
    if not isinstance(service, str) or not SERVICE.fullmatch(service): raise ValueError("a service name is [a-z][a-z0-9]{0,31}")
    return service + "_user"


UID = re.compile(r"[1-9][0-9]{0,18}")
LIMIT = 50
# %s: the person, the link kind's number, the quoted field name (a cheap pre-filter; pick() parses the body and decides)
SQL = ("SELECT n.id::text, n.body, n.by::text, l.by::text FROM link l JOIN node n ON n.id = l.src "
       "WHERE l.dst = %s AND l.kind = %s AND core_may_see(n.id) AND position(%s in n.body) > 0 ORDER BY n.id LIMIT 50")


# every target of the counted record's links of that kind, with each link's writer (%s: the record, the link kind's number)
SQL_TARGETS = "SELECT l.dst::text, l.by::text FROM link l WHERE l.src = %s AND l.kind = %s ORDER BY l.dst LIMIT 50"


def params(person, kind, service): return (str(person), int(kind), '"%s"' % field(service))


def shared(targets, trusted, person):
    """rows of SQL_TARGETS -> True when a trusted link ties the record to anyone but ``person`` (or the read came back full)"""
    return len(targets) >= LIMIT or any(str(dst) != str(person) and trusted(by) for dst, by in targets)


def pick(rows, trusted, service, person=None):
    """rows of SQL -> ("one", uid, record id, the record's writer) | ("none", None, None, None) | ("many", None, None, None).
    person: when given, a record counts only when its `person` field names that person (the door's reader check)"""
    f, found = field(service), []
    for nid, body, node_by, link_by in rows:
        try: b = json.loads(body)
        except (TypeError, ValueError): continue
        if not isinstance(b, dict) or f not in b: continue
        if not (trusted(node_by) and trusted(link_by)): continue
        if person is not None and str(b.get("person")) != str(person): continue
        found.append((nid, b[f], node_by))
    if len(rows) >= LIMIT or len(found) > 1: return "many", None, None, None
    if not found: return "none", None, None, None
    v = found[0][1]
    v = str(v) if isinstance(v, (int, str)) and not isinstance(v, bool) else ""
    return ("one", v, found[0][0], found[0][2]) if UID.fullmatch(v) else ("none", None, None, None)
