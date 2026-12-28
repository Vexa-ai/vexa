"""The earlier texts (core/sql/records/earlier-texts.sql): each edit keeps the body before it once, whole, in node_rev; the edit's fact
names the revision only.
1. core_body_at answers every revision of a chain of edits, text and sha256, to a holder of change; to anybody else nothing.
2. An edit's fact holds no text; its row in node_rev holds the text before it, with the fact's who, when and transaction.
3. A record read (core_nodes_read) gives an edit's fact back with `prev`, the text before it, to whoever may change the record.
4. core_edit_body is the owner's: neither core_app nor PUBLIC may run it.
5. core_node_rev_check finds 0; a row without its edit is counted.
10. An erase: no earlier text of what was erased is left, the tombstone's own edit included; the rows of a record that stays stay."""
import hashlib, json
from lib import *

su, app = fresh_db("core_history"); w = World("core_history", su, app); C = Checks()
H = lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()
A = w.person(9401, "owner"); S = w.person(9402, "stranger")
mk = lambda body: w.run(A, "SELECT core_node_new(%s)::text", (body,))[0][0]
def edit(n, body): w.run(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (body, n))
def at(who, n, rv): return w.run(who, "SELECT b, h FROM core_body_at(%s, %s)", (n, rv))
READ = ("SELECT facts FROM core_nodes_read(ARRAY[%s]::uuid[], NULL, NULL, 50, NULL, NULL, NULL, NULL, NULL, 0, false, false, false,"
        " NULL, NULL, NULL, 0)")

# 1. a chain of edits
texts = ["v1", "v2 ünïcode", "", "v4 " + "x" * 5000, "v5"]
n = mk(texts[0])
for t in texts[1:]: edit(n, t)
C.add("1. every revision comes back, text and hash, to a holder of change",
      [at(A, n, v) for v in range(1, 6)] == [[(t, H(t))] for t in texts])
C.add("...and to nobody else; no revision 0 or 6", at(S, n, 1) == [] and at(A, n, 0) == [] and at(A, n, 6) == [])

# 2. the fact and its row
C.add("2. no edit fact holds a text", w.one("SELECT count(*) FROM fact WHERE node = %s AND body ? 'prev'", (n,)) == 0)
C.add("...each row holds the text before its edit, with its fact's who, when and transaction",
      w.one("SELECT count(*) FROM node_rev v JOIN fact f ON f.node = v.node AND f.source = 'core' AND f.body->>'op' = 'node.edit'"
            " AND (f.body->>'rev')::int = v.rev WHERE v.node = %s AND (v.by, v.at, v.tx) = (f.by, f.at, f.tx)", (n,)) == 4
      and [r[0] for r in w.rows("SELECT prev FROM node_rev WHERE node = %s ORDER BY rev", (n,))] == texts[:-1])

# 3. read back with its fact
facts = w.run(A, READ, (n,))[0][0]
edits = sorted((f["body"]["rev"], f["body"].get("prev")) for f in facts if f["body"].get("op") == "node.edit")
C.add("3. a record read gives each edit's fact with the text before it, to its holder of change",
      edits == [(r, texts[r - 2]) for r in range(2, 6)], edits)
C.add("...and gives the stranger no record", w.run(S, READ, (n,)) == [])

# 4. who may run it
C.add("4. core_edit_body is the owner's only",
      not w.one("SELECT has_function_privilege('core_app', 'core_edit_body(uuid, text, jsonb, boolean)', 'execute')")
      and not w.one("SELECT has_function_privilege('public', 'core_edit_body(uuid, text, jsonb, boolean)', 'execute')"))

# 5. the check
C.add("5. the check finds 0", w.one("SELECT core_node_rev_check()") == 0)
su.execute("INSERT INTO node_rev (node, rev, by, prev) VALUES (%s, 99, %s, 'stray')", (n, A))
C.add("...a row without its edit is counted", w.one("SELECT core_node_rev_check()") == 1)
su.execute("DELETE FROM node_rev WHERE node = %s AND rev = 99", (n,))

# 10. an erase (a brain with an operator: an erase takes nothing in one without)
OP = w.person(9407, json.dumps({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
E = w.person(9406, json.dumps({"kind": "Person", "name": "erased"}))
ne = w.run(E, "SELECT core_node_new('secret one')::text")[0][0]
for t in ("secret two", "secret three"): w.run(E, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (t, ne))
w.run(E, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Person", "name": "erased", "secret": 4}), E))
kept = w.one("SELECT count(*) FROM node_rev WHERE node <> ALL (%s::uuid[])", ([E, ne],))
before = w.one("SELECT count(*) FROM node_rev WHERE node = ANY (%s::uuid[])", ([E, ne],))
w.run(E, "SELECT core_erase_self(%s)", ("hash-earlier-10",))
C.add("10. an erase: no earlier text of what was erased is left, the tombstone's own edit included",
      before == 3 and w.one("SELECT count(*) FROM node WHERE id = %s", (ne,)) == 0 and w.one("SELECT count(*) FROM node_rev WHERE node = ANY (%s::uuid[]) OR prev LIKE '%%secret%%'", ([E, ne],)) == 0, before)
C.add("...the rows of the records that stay stay, and the check finds 0",
      w.one("SELECT count(*) FROM node_rev") == kept and w.one("SELECT core_node_rev_check()") == 0)
su.close(); app.close()
finish("earlier_body", C, "earlier texts: kept once in node_rev, answered by revision and with their edit's fact to holders of change only; an erase leaves none",
       {}, "core/sql; a stray row written as the stand's superuser")
