"""POST /v1/apply with a stand-in database: a request says exactly one of three things; who may not is refused before anything is read;
a look is a write that is taken back, and says what stands in the way; what the database refuses is a 409 with its reason and answer;
what was written is judged by a batch's checks before it is kept.
  python3 core/tests/api/records/test_releases.py"""

import json
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg

from core.api.records import releases
from core.api.records import requests
from core.api.request import context
from core.api.request import errors
from core.api.request import time_bound
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks()
ME = "00000000-0000-4000-8000-000000000009"
ANSWER = {"changes": [], "access": [], "fit": [], "marked": [], "in_the_way": [], "digest": "d" * 64}
LIST = [{"package": "Notes", "version": "1.0.0", "records": []}]


EVERYONE = "00000000-0000-0000-0000-000000000001"


class Refused(psycopg.errors.CheckViolation):
    """what the database raises for a request it does not write"""
    def __init__(s, constraint, answer):
        super().__init__("it cannot go in"); s.constraint, s.answer = constraint, answer

    @property
    def diag(s):
        said = {"constraint_name": s.constraint, "message_primary": "it cannot go in", "message_detail": s.answer and json.dumps(s.answer),
                "source_function": "exec_stmt_raise"}
        return type("Diag", (), said)


class Database:
    """answers core_apply, and the records it is said to have written"""
    def __init__(s, wrote=(), refuses=None): s.wrote, s.refuses, s.asked, s.kept = list(wrote), refuses, None, None; s.sent = []

    def execute(s, sql, args=()):
        s.rows = []; s.sent.append((sql, args, time_bound.most()))
        if "core_apply(" in sql:
            s.asked = args
            if s.refuses: raise s.refuses
            s.rows = [(dict(ANSWER),)]
        elif "core_place_reader(" in sql: s.rows = [(None,)]                # everyone: judged as the caller
        elif "pg_current_xact_id" in sql: s.rows = s.wrote
        elif "core_receipt_of" in sql: s.rows = [(None,)]
        elif "to_regprocedure" in sql: s.rows = [(None,)]
        return s

    def fetchone(s): return s.rows[0] if s.rows else None
    def fetchall(s): return s.rows


class Transaction:
    def __init__(s, db): s.db = db
    def __enter__(s): return s.db
    def __exit__(s, *raised): s.db.kept = raised[0] is None


def ask(body, dry=False, db=None, rid=None):
    """(the answer, or (status, reason, message), and the database)"""
    db = db or Database(); requests.transaction.tx = lambda caller: Transaction(db)
    try: return releases.apply(ME, body, rid, dry), db
    except errors.Fail as f: return (f.status, f.extra.get("reason"), f.msg), db


for name, body, dry in (("nothing", {}, False), ("a digest and a list", {"digest": "a" * 64, "only": ["new"]}, False), ("a digest and a look", {"digest": "a" * 64}, True),
                        ("a word that is no kind of change", {"only": ["new", "moved"]}, False), ("an empty list", {"only": []}, False)):
    got, db = ask(dict(body, releases=LIST), dry)
    C.add("a request that says %s is 400, and nothing is asked" % name, got[0] == 400 and db.asked is None, got)
got, db = ask({"releases": LIST, "only": ["new"], "scope": "all"})
C.add("a field that is not read is refused", got[:2] == (400, "unknown_field") and db.asked is None, got)
got, db = ask({"releases": {}, "only": ["new"]}); C.add("releases is a list", got[0] == 400 and db.asked is None, got)

got, db = ask({"releases": LIST, "digest": "a" * 64})
C.add("a digest is handed to the database, and what it wrote is kept", got == ANSWER and json.loads(db.asked[0]) == LIST and db.asked[1:] == ("a" * 64, None, EVERYONE) and db.kept, (got, db.asked))
C.add("it has its own bound, for a statement too, and the request has the ordinary one again after it", {m for _, _, m in db.sent} == {time_bound.RELEASE_MAX_S}
      and "statement_timeout" in db.sent[0][0] and "core_apply(" in db.sent[1][0] and 0 <= (time_bound.RELEASE_MAX_S + 1) * 1000 - int(db.sent[0][1][0][:-2]) < 5000 and time_bound.most() == time_bound.TX_MAX_S, db.sent)
got, db = ask({"releases": LIST, "only": ["new", "gains"]})
C.add("the kinds of change that may happen are handed on", got == ANSWER and db.asked[1:] == (None, ["new", "gains"], EVERYONE) and db.kept, (got, db.asked))
got, db = ask({"releases": LIST}, dry=True)
C.add("a look is written whole and taken back", got == dict(ANSWER, dry_run=True) and db.asked[1:] == (None, list(releases.ONLY), EVERYONE) and db.kept is False, (got, db.asked, db.kept))

GROUP = "00000000-0000-4000-8000-0000000000aa"
got, db = ask({"releases": LIST, "only": ["new"], "at": GROUP}); C.add("a place is handed on", got == ANSWER and db.asked[-1] == GROUP, (got, db.asked))
got, db = ask({"releases": LIST, "only": ["new"], "at": "the sales team"}); C.add("a place is an id", got[0] == 400 and db.asked is None, got)

ways = dict(ANSWER, in_the_way=[{"package": "Notes", "what": "needs", "name": "Base", "why": "Notes uses Base"}])
got, db = ask({"releases": LIST}, True, Database(refuses=Refused("apply_in_the_way", ways)))
C.add("a look says what stands in the way", got == dict(ways, dry_run=True), got)
for constraint, reason in releases.REASONS.items():
    try: requests.transaction.tx = lambda caller: Transaction(Database(refuses=Refused(constraint, ways))); releases.apply(ME, {"releases": LIST, "only": ["new"]}); got = None
    except errors.Fail as f: got = (f.status, f.extra.get("reason"), f.extra.get("answer"))
    C.add("%s is 409 %s, with the answer" % (constraint, reason), got == (409, reason, ways), got)
got, db = ask({"releases": LIST, "digest": "d" * 64}, db=Database(refuses=Refused("apply_changed_since", None)))
C.add("changed since, refused before the database had looked: 409 with no answer beside it", got[:2] == (409, "changed_since"), got)
got, db = ask({"releases": LIST, "only": ["new"]}, db=Database(refuses=Refused("some_rule", {})))
C.add("...and the ordinary bound is back after a refusal", time_bound.most() == time_bound.TX_MAX_S)
C.add("another refusal of the database is what it is at every door", got[:2] == (409, "refused"), got)

node = "00000000-0000-4000-8000-00000000000a"
bad_tool = json.dumps({"kind": "Tool", "name": "t", "calls": [{"tool": "batch", "args": {"ops": []}}, {"tool": "get_node", "args": {}}]})
got, db = ask({"releases": LIST, "only": ["new"]}, db=Database([(node, bad_tool, True)]))
C.add("a tool that could never run is refused, and nothing is kept", got[0] == 400 and db.kept is False, got)
got, db = ask({"releases": LIST}, True, Database([(node, bad_tool, True)])); C.add("...and a look says it too", got[0] == 400, got)
got, db = ask({"releases": LIST, "only": ["new"]}, db=Database([(node, json.dumps({"kind": "Mapping", "name": "m"}), True)]))
C.add("a mapping the worker's checker refuses is refused by its name", got[:2] == (409, "refused") and " m: " in got[2] and db.kept is False, got)
got, db = ask({"releases": LIST, "only": ["new"]}, db=Database([(node, json.dumps({"kind": "Mapping", "name": "m"}), False)]))
C.add("...but one that only got a link is not judged again", got == ANSWER, got)

for held in ("bound", "limited", "validate_effects"):
    setattr(context.AGENT, held, ME); got, db = ask({"releases": LIST}, True); setattr(context.AGENT, held, None)
    C.add("a session that is %s applies nothing, and nothing is asked" % held, got[:2] == (403, "not_allowed") and db.asked is None, got)
context.LOCAL.cause = {"automation": "a"}; got, db = ask({"releases": LIST}, True); context.LOCAL.cause = None
C.add("no step of an automation applies", got[:2] == (403, "not_allowed") and db.asked is None, got)
C.done("releases")
