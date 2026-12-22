"""job lease (core/sql/66-job-lease.sql, schema step 56): a session's lease, and the cause it stamps.
A session's lease is set only on a record its caller may change, and only for the caller's own session; while it holds one, every
fact written with core.session naming it (a caller's own fact and the change record of an edit) carries {job, rev, session} as its
cause; nothing is stamped without core.session, for another caller's session, after the lease ends, or once the leased record is
gone; a body with its own cause is still refused; an automation's cause is untouched. inbox:<name> is a declaration key the core
reads, with its shape checked."""
import json
from lib import *

su, app = fresh_db("core_job_lease"); w = World("core_job_lease", su, app); C = Checks()
ANA = w.person(9801, "ana"); BEN = w.person(9802, "ben")


def mk(who, body):
    return w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]


def new_session(who):
    return w.run(who, "SELECT core_tool_session_new()::text")[0][0]


def lease_set(who, session, job, rev):
    return w.act(who, "SELECT core_tool_session_lease_set(%s, %s, %s)", (session, job, rev))


def lease_of(who, session):
    return w.run(who, "SELECT core_tool_session_lease(%s)", (session,))[0][0]


def write_in(who, session, node, body, cause_setting=None):
    """a fact and an edit of node, in one transaction with core.session set as brain-api sets it -> the causes of the facts written"""
    with As(w.app, who) as x:
        x.execute("SELECT set_config('core.session', %s, true)", (session or "",))
        if cause_setting:
            x.execute("SELECT set_config('core.cause', %s, true)", (cause_setting,))
        x.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'test')", (node, json.dumps(body)))
        rev = x.execute("SELECT rev FROM node WHERE id = %s", (node,)).fetchone()[0]
        x.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (json.dumps({"kind": "Note", "n": rev}), rev + 1, node))
    rows = w.rows("SELECT body->'cause' FROM fact WHERE node = %s ORDER BY id DESC LIMIT 2", (node,))
    return [r[0] for r in rows]


JOB = mk(ANA, {"kind": "Work", "title": "claimed"})
NOTE = mk(ANA, {"kind": "Note", "n": 0})
BENS = mk(BEN, {"kind": "Work", "title": "ben's"})
s = new_session(ANA)

C.add("a new session holds no lease", lease_of(ANA, s) is None)
C.add("a record the caller may not change cannot be leased", lease_set(ANA, s, BENS, 2).startswith("refused"), lease_set(ANA, s, BENS, 2))
C.add("a lease names a rev of at least 1", lease_set(ANA, s, JOB, 0).startswith("refused"))
C.add("another caller cannot lease in it", w.run(BEN, "SELECT core_tool_session_lease_set(%s, %s, %s)", (s, BENS, 2))[0][0] is False)
C.add("its caller leases a record it may change", w.run(ANA, "SELECT core_tool_session_lease_set(%s, %s, %s)", (s, JOB, 2))[0][0] is True)
C.add("the lease reads {job, rev}", lease_of(ANA, s) == {"job": JOB, "rev": 2}, lease_of(ANA, s))
C.add("another caller reads no lease in it", lease_of(BEN, s) is None)

causes = write_in(ANA, s, NOTE, {"kind": "note", "text": "done under the claim"})
want = {"job": JOB, "rev": 2, "session": s}
C.add("under the lease: the caller's fact and the edit's change record carry {job, rev, session}", causes == [want, want], causes)
C.add("no core.session: nothing is stamped", write_in(ANA, None, NOTE, {"kind": "note"}) == [None, None])
C.add("core.session not an id: nothing is stamped, nothing refused", write_in(ANA, "not-a-session", NOTE, {"kind": "note"}) == [None, None])
NOTE_B = mk(BEN, {"kind": "Note", "n": 0})
C.add("another caller's writes with ana's session set are not stamped", write_in(BEN, s, NOTE_B, {"kind": "note"}) == [None, None])
r = w.act(ANA, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'test')", (NOTE, json.dumps({"kind": "note", "cause": {"job": JOB}})))
C.add("a body with its own cause is still refused", r.startswith("refused"), r)
auto = json.dumps({"automation": JOB, "rev": 1, "item": JOB, "depth": 1})
got = write_in(ANA, s, NOTE, {"kind": "note"}, cause_setting=auto)
C.add("an automation's cause wins over a lease (the worker's writes are never a job's)", all(g and g.get("automation") == JOB and "job" not in g for g in got), got)

C.add("lease end: job NULL", w.run(ANA, "SELECT core_tool_session_lease_set(%s, NULL, NULL)", (s,))[0][0] is True and lease_of(ANA, s) is None)
C.add("after the lease ends nothing is stamped", write_in(ANA, s, NOTE, {"kind": "note"}) == [None, None])

GONE = mk(ANA, {"kind": "Work", "title": "to go"})
w.run(ANA, "SELECT core_tool_session_lease_set(%s, %s, 1)", (s, GONE))
with w.su.transaction():                                         # SETUP ONLY: the record goes (as erase would), triggers off
    w.su.execute("SET LOCAL session_replication_role = replica")
    for sql in ("DELETE FROM link WHERE src = %s OR dst = %s", "DELETE FROM fact WHERE node = %s OR node = %s", "DELETE FROM node WHERE id = %s OR id = %s"):
        w.su.execute(sql, (GONE, GONE))
C.add("a lease on a record that is gone reads as none", lease_of(ANA, s) is None)

C.add("nobody reads the table directly", not w.act(ANA, "SELECT lease FROM tool_session").startswith("seen"), w.act(ANA, "SELECT lease FROM tool_session"))

ok_shape = {"title": "Waiting", "kind": "Work", "where": {"all": []}, "show": ["title"], "lim": 5}
C.add("inbox:<name> is a key the core reads", w.one("SELECT b2_decl_key('inbox:agent-jobs')") is True)
C.add("inbox: a malformed name is the core's and refused", w.one("SELECT b2_decl_key('inbox:Agent Jobs')") is False)
C.add("inbox: the shape {title, kind, where, show?, lim?} passes", w.one("SELECT b2_decl_bad('inbox:x', %s::jsonb)", (json.dumps(ok_shape),)) is None)
C.add("inbox: another key or a missing where is refused", w.one("SELECT b2_decl_bad('inbox:x', %s::jsonb)", (json.dumps({"title": "t", "kind": "Work", "where": {}, "run": 1}),)) is not None
      and w.one("SELECT b2_decl_bad('inbox:x', %s::jsonb)", (json.dumps({"title": "t", "kind": "Work"}),)) is not None)
C.add("an older key still reads as before", w.one("SELECT b2_decl_key('sensor:screen')") is True and w.one("SELECT b2_decl_key('connect:Bad')") is False)

finish("79_job_lease", C, "job lease: own session only, changeable records only, every fact under it carries {job, rev, session}; inbox:<name> declared")
