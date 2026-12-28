"""A settings revision's new rights reach every existing account (core/sql/access/operator.sql). A Person's account nodes are
made at sign-in with the rights the settings declare then; a revision that adds a right does not reach them by itself.
core_account_rights(person, entries), called by the operator, adds each
declared right missing on an existing node, as the Person; core_identities() lists the identities, to the operator only.
  stand: as the other core tests (lib.py); python3 core/tests/access/account_rights.py   exit 0 = every check holds"""
import json, psycopg
from lib import *

w = World("core_account_rights"); su = w.su; C = Checks(); run = w.run
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(2, "operator"); P = w.person(3, "a person"); Q = w.person(4, "another person"); X = w.person(5, "an outsider")
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
def one(caller, sql, p=()):
    with As(w.app, caller) as x: return x.execute(sql, p).fetchone()[0]
GA = str(one(OP, "SELECT id FROM core_node_key('a:group', '{\"kind\":\"Group\",\"name\":\"A\"}')"))   # the seed Groups: the operator's nodes at their keys
GB = str(one(OP, "SELECT id FROM core_node_key('b:group', '{\"kind\":\"Group\",\"name\":\"B\"}')"))
def account(person, keys, rights):
    """sign-in's writes, as the Person: its own Group at account-group:<person>, the Person a member, then each key's node in that Group's
    key space with the rights declared at that time"""
    g = str(one(person, "SELECT id FROM core_node_key(%s, '{\"kind\":\"Group\",\"name\":\"Account\"}')", ("account-group:" + person,)))
    w.link(person, person, g, MEMBER)
    out = {}
    for k in keys:
        with As(w.app, person) as x:                                    # the node and its rights in one transaction
            n = str(x.execute("SELECT id FROM core_node_space_key(%s, %s, '{\"kind\":\"Collection\"}')", (g, k)).fetchone()[0])
            for grp, kind in rights: x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (grp, n, kind))
        su.execute("INSERT INTO core_declared_node VALUES (%s)", (n,))   # the mark sign-in sets (core_account_mark): only such a node takes rights
        out[k] = n
    return g, out
gP, nP = account(P, ["items", "notes"], [(GA, CHANGE)])                 # made under the old declaration: a:group change only
gQ, nQ = account(Q, ["items"], [(GA, CHANGE)])
# a declared right names its Group by id (sign-in reads the setting's ids)
ENT = [{"key": "items", "rights": [{"group": GA, "kind": "change"}, {"group": GB, "kind": "change"}]},
       {"key": "notes", "rights": [{"group": GB, "kind": "see"}]},
       {"key": "absent", "rights": [{"group": GB, "kind": "change"}]}]
def has(src, dst, kind): return su.execute("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (src, dst, kind)).fetchone()[0] == 1
C.add("setup: the account nodes hold the old rights only", has(GA, nP["items"], CHANGE) and not has(GB, nP["items"], CHANGE) and not has(GB, nP["notes"], SEE))
ids = sorted(str(r[0]) for r in run(OP, "SELECT core_identities()"))
C.add("core_identities: the operator gets every identity (%d)" % len(ids), {OP, P, Q, X} <= set(ids), ids)
C.refused("core_identities: anyone else is refused", lambda: run(P, "SELECT core_identities()"), "only the operator")
C.refused("core_account_rights: anyone else is refused, the Person itself too", lambda: run(P, "SELECT core_account_rights(%s, %s::jsonb)", (P, json.dumps(ENT))), "only the operator")
n1 = one(OP, "SELECT core_account_rights(%s, %s::jsonb)", (P, json.dumps(ENT)))
C.add("the declared rights missing on P's existing nodes are added (2: b change on items, b see on notes); a key with no node is left (%s)" % n1,
      n1 == 2 and has(GB, nP["items"], CHANGE) and has(GB, nP["notes"], SEE) and has(GA, nP["items"], CHANGE), n1)
by = su.execute("SELECT by FROM link WHERE src = %s AND dst = %s AND kind = %s", (GB, nP["items"], CHANGE)).fetchone()[0]
C.add("added as the Person (by = P), the authority sign-in uses", str(by) == P, by)
facts = su.execute("SELECT count(*) FROM fact WHERE node = %s AND body->>'op' = 'link.add' AND source = 'core'", (nP["items"],)).fetchone()[0]
C.add("the added link is recorded on the node (link.add facts: %d)" % facts, facts >= 2, facts)
C.add("again: nothing added (idempotent)", one(OP, "SELECT core_account_rights(%s, %s::jsonb)", (P, json.dumps(ENT))) == 0)
C.add("another account: its own nodes only (1 added on Q's items; P's untouched)", one(OP, "SELECT core_account_rights(%s, %s::jsonb)", (Q, json.dumps(ENT))) == 1 and has(GB, nQ["items"], CHANGE))
C.add("an identity with no account: 0, nothing written", one(OP, "SELECT core_account_rights(%s, %s::jsonb)", (X, json.dumps(ENT))) == 0)
C.add("a node that is not an identity: 0", one(OP, "SELECT core_account_rights(%s, %s::jsonb)", (GA, json.dumps(ENT))) == 0)
w.unlink(P, GB, nP["notes"], SEE) if False else None
C.add("a right it did not give stays, declared or not (a:group change on P's items)", has(GA, nP["items"], CHANGE))
C.refused("more than 8 entries are refused", lambda: run(OP, "SELECT core_account_rights(%s, %s::jsonb)", (P, json.dumps([ENT[0]] * 9))), "at most 8")
bad = [{"key": "items", "rights": [{"group": GA, "kind": "member"}, {"group": 7, "kind": "see"}]}, {"key": 5, "rights": []}]
C.add("a malformed right or entry is skipped (0)", one(OP, "SELECT core_account_rights(%s, %s::jsonb)", (P, json.dumps(bad))) == 0)
caller = one(OP, "SELECT core_account_rights(%s, %s::jsonb), current_setting('core.caller')", (P, "[]"))
with As(w.app, OP) as x: x.execute("SELECT core_account_rights(%s, %s::jsonb)", (P, json.dumps(ENT))); back = x.execute("SELECT current_setting('core.caller')").fetchone()[0]
C.add("the caller is put back after the call (%s)" % back, back == OP, back)
finish("account_rights", C, "account rights: a settings revision's rights reach existing accounts, added as each Person, idempotent, operator only",
       {}, "plain SQL by core_app with core.caller; a fresh database; an operator named in core_operator_id")
