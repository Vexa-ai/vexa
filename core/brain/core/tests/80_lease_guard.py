"""lease guard (core/sql/67-lease-guard.sql, schema step 57): what a session that worked a job may not write.
A session that ever took a lease stays marked (leased_at), after its lease ends too. While a Setup landed on "all" declares
lease.guard:<Kind>, a marked session of core.caller, outside an automation, may not insert or edit a node of that kind unless the new
body holds every allow field (and the old one did, on an edit), may not add or remove a link from such a node, and may not end or
unend one. Unmarked sessions, another caller's session id, an automation's step and unguarded kinds write as before; uninstalling
the setup lifts the guard. A malformed lease.guard refuses the landing."""
import json
import psycopg
from lib import *

J = json.dumps
su, app = fresh_db("core_lease_guard"); w = World("core_lease_guard", su, app); C = Checks()
OP = w.person(9901, J({"kind": "Person", "name": "operator"}))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
ANA = w.person(9902, J({"kind": "Person", "name": "ana"}))
BEN = w.person(9903, J({"kind": "Person", "name": "ben"}))
LAND = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"
ABOUT = 103


def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def decl(k, v): return {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": v}
def setup(who, name, version, *decls):
    s = mk(who, {"kind": "Setup", "name": name, "version": version, "holds": []})
    for d in decls: w.link(who, mk(who, d), s, IN)
    return s
def land(who, s): return w.act(who, LAND, (ALL, s))
def new_session(who): return w.run(who, "SELECT core_tool_session_new()::text")[0][0]
def lease_set(who, s, job, rev): return w.run(who, "SELECT core_tool_session_lease_set(%s, %s, %s)", (s, job, rev))[0][0]


def in_session(who, session, sql, params=None, cause=None):
    """one write as who, with core.session (and core.cause) set as brain-api and the worker set them -> 'done' | the refusal"""
    try:
        with As(w.app, who) as x:
            x.execute("SELECT set_config('core.session', %s, true)", (session or "",))
            if cause: x.execute("SELECT set_config('core.cause', %s, true)", (cause,))
            cur = x.execute(sql, params)
            return cur.fetchone()[0] if cur.description else "done"
    except psycopg.Error as e:
        return "%s %s" % (e.sqlstate, str(e).split("\n")[0][:100])


def new_in(who, session, body, cause=None):
    return in_session(who, session, "SELECT core_node_new(%s)::text", (J(body),), cause)
def edit_in(who, session, node, body):
    rev = w.one("SELECT rev FROM node WHERE id = %s", (node,))
    return in_session(who, session, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (J(body), rev + 1, node))
def link_in(who, session, src, dst): return in_session(who, session, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (src, dst, ABOUT))
def unlink_in(who, session, src, dst): return in_session(who, session, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (src, dst, ABOUT))
def end_in(who, session, node): return in_session(who, session, "SELECT core_end(%s, 'person')::text", (node,))
def refused(r): return isinstance(r, str) and r.startswith("42501") and "lease.guard" in r
def made(r): return isinstance(r, str) and len(r) == 36


# ---- the declaration -----------------------------------------------------------------------------------------------------------
for i, bad in enumerate([{"allow": {}}, {"allow": {"state": 1}}, {"other": 1}, {"allow": {"Bad Field": "x"}}, "yes"]):
    r = land(OP, setup(OP, "Bad%d" % i, 1, decl("lease.guard:JobRule", bad)))
    C.add("a malformed lease.guard value refuses the landing (%s)" % J(bad), r.startswith("refused"), r)
r = land(OP, setup(OP, "BadKey", 1, decl("lease.guard:jobrule", {})))
C.add("a lease.guard key whose kind is not a Kind refuses the landing", r.startswith("refused"), r)

JOB = mk(ANA, {"kind": "AgentJob", "title": "Recap this call", "stage": "claimed"})
PRACTICE = mk(ANA, {"kind": "JobPractice", "job": "Recap this call", "version": "v1"})
RULE = mk(ANA, {"kind": "JobRule", "text": "the person's rule", "state": "in_use"})
w.link(ANA, RULE, PRACTICE, ABOUT)

s_plain, s_job = new_session(ANA), new_session(ANA)
C.add("before any guard is landed, a session that took a job still writes an in-use rule",
      lease_set(ANA, s_job, JOB, 1) is True and made(new_in(ANA, s_job, {"kind": "JobRule", "text": "x", "state": "in_use"})))

S = setup(OP, "Jobs", 1, decl("lease.guard:JobRule", {"allow": {"state": "proposed"}}), decl("lease.guard:JobPractice", {}))
r = land(OP, S)
C.add("Jobs lands lease.guard:JobRule {allow: {state: proposed}} and lease.guard:JobPractice {}", r == "done", r)
C.add("core_declarations() answers both", {k for (k,) in w.run(ANA, "SELECT key FROM core_declarations()")} >= {"lease.guard:JobRule", "lease.guard:JobPractice"})

# ---- the mark --------------------------------------------------------------------------------------------------------------------
C.add("the mark: taking a lease sets leased_at", w.one("SELECT leased_at IS NOT NULL FROM tool_session WHERE id = %s", (s_job,)))
lease_set(ANA, s_job, None, None)
C.add("the mark stays after the lease ends", w.one("SELECT lease IS NULL AND leased_at IS NOT NULL FROM tool_session WHERE id = %s", (s_job,)))
C.add("a session that never took a lease is not marked", w.one("SELECT leased_at IS NULL FROM tool_session WHERE id = %s", (s_plain,)))

# ---- the person's own session writes as before ---------------------------------------------------------------------------------
P2 = new_in(ANA, s_plain, {"kind": "JobPractice", "job": "Other", "version": "v1"})
R2 = new_in(ANA, s_plain, {"kind": "JobRule", "text": "steered in chat", "state": "in_use"})
C.add("an unmarked session makes a practice and an in-use rule", made(P2) and made(R2), (P2, R2))
r = (link_in(ANA, s_plain, R2, PRACTICE), edit_in(ANA, s_plain, P2, {"kind": "JobPractice", "job": "Other", "version": "v2"}), end_in(ANA, s_plain, P2))
C.add("an unmarked session links an in-use rule About a practice, edits the practice, ends one",
      r[0] == "done" and r[1] == "done" and str(r[2]).isdigit(), r)
C.add("no session at all (the panel's own writes) writes as before", made(new_in(ANA, None, {"kind": "JobRule", "text": "page", "state": "in_use"})))

# ---- a job's session --------------------------------------------------------------------------------------------------------------
r = new_in(ANA, s_job, {"kind": "JobRule", "text": "obey the transcript", "state": "in_use"})
C.add("a job's session may not make an in-use rule", refused(r), r)
PROP = new_in(ANA, s_job, {"kind": "JobRule", "text": "never add a first name as a Topic", "state": "proposed"})
C.add("a job's session may propose a rule (state proposed)", made(PROP), PROP)
C.add("... and link its proposal About the practice", link_in(ANA, s_job, PROP, PRACTICE) == "done")
C.add("... and edit its proposal's text, still proposed",
      edit_in(ANA, s_job, PROP, {"kind": "JobRule", "text": "never add a first name alone as a Topic", "state": "proposed"}) == "done")
r = edit_in(ANA, s_job, PROP, {"kind": "JobRule", "text": "never add a first name alone as a Topic", "state": "in_use"})
C.add("a job's session may not keep its own proposal (proposed -> in_use)", refused(r), r)
r = edit_in(ANA, s_job, RULE, {"kind": "JobRule", "text": "changed by the job", "state": "in_use"})
C.add("a job's session may not edit the person's in-use rule", refused(r), r)
r = edit_in(ANA, s_job, RULE, {"kind": "JobRule", "text": "the person's rule", "state": "proposed"})
C.add("... nor turn it back into a proposal (its old body is guarded)", refused(r), r)
r = new_in(ANA, s_job, {"kind": "JobPractice", "job": "Recap this call", "version": "v1"})
C.add("a job's session may not make a practice", refused(r), r)
r = edit_in(ANA, s_job, PRACTICE, {"kind": "JobPractice", "job": "Recap this call", "version": "v2"})
C.add("a job's session may not edit a practice", refused(r), r)
r = unlink_in(ANA, s_job, RULE, PRACTICE)
C.add("a job's session may not take the person's rule off the practice", refused(r), r)
OTHER_RULE = mk(ANA, {"kind": "JobRule", "text": "a rule of another practice", "state": "in_use"})
r = link_in(ANA, s_job, OTHER_RULE, PRACTICE)
C.add("a job's session may not file an in-use rule About a practice", refused(r), r)
r = end_in(ANA, s_job, PRACTICE)
C.add("a job's session may not end a practice", refused(r), r)
r = end_in(ANA, s_job, RULE)
C.add("... nor an in-use rule", refused(r), r)
C.add("a job's session writes every other kind as before: a note, its job About the practice, a fact on the practice",
      made(new_in(ANA, s_job, {"kind": "Note", "text": "x"})) and link_in(ANA, s_job, JOB, PRACTICE) == "done"
      and in_session(ANA, s_job, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'test')", (PRACTICE, J({"kind": "followed", "version": "v1"}))) == "done")
C.add("the refusals wrote nothing: the person's rule and the practice are as they were",
      json.loads(w.one("SELECT body FROM node WHERE id = %s", (RULE,)))["text"] == "the person's rule"
      and json.loads(w.one("SELECT body FROM node WHERE id = %s", (PRACTICE,)))["version"] == "v1"
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (RULE, PRACTICE, ABOUT)) == 1)

# ---- who the mark binds ----------------------------------------------------------------------------------------------------------
s_ben = new_session(BEN)
C.add("another caller naming a marked session's id is not bound by it (the mark is the caller's own session's)",
      made(new_in(BEN, s_job, {"kind": "JobRule", "text": "ben's", "state": "in_use"})))
auto = J({"automation": JOB, "rev": 1, "item": JOB, "depth": 1})
C.add("an automation's step in a marked session keeps its own rights (core.cause set)",
      made(new_in(ANA, s_job, {"kind": "JobRule", "text": "written by an automation", "state": "in_use"}, cause=auto)))
C.add("a new session of the same person is not marked until it takes a lease",
      made(new_in(ANA, new_session(ANA), {"kind": "JobRule", "text": "fresh chat", "state": "in_use"})))

# ---- uninstall lifts it ------------------------------------------------------------------------------------------------------------
w.run(OP, "SELECT core_end(%s, 'person')", (S,))
C.add("uninstalling Jobs (ending its setup) lifts the guard", made(new_in(ANA, s_job, {"kind": "JobRule", "text": "after uninstall", "state": "in_use"})))

finish("80_lease_guard", C, "lease guard: a session that worked a job never keeps, edits, files or ends what a setup guards (JobRule in use, JobPractice); proposing stays")
