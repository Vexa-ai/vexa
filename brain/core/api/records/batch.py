"""A batch of operations written in one transaction, or tried and rolled back."""

import json
import psycopg

from core.api.records import above
from core.api.records import budget
from core.api.records import grouped_writes
from core.api.records import keys as records_keys
from core.api.records import kinds
from core.api.records import operations
from core.api.records import requests
from core.api.records import write_rules
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

class Dry(Exception):                             # raised inside the transaction, so a dry run rolls back whole
    def __init__(s, out): s.out = out


class Again(Exception):
    """the database asks for the whole write again (40001), or ended it in a deadlock (40P01): another write changed what its locks were
    chosen by, or crossed them"""


STARTS = 3  # how often one write is begun: the first time beside other filings, then alone


def write(caller, ops, pre=None, post=None, rid=None, dry=False, sent=None, make=None, *, account_folders=()):
    """run write ops in one transaction: all or none.
    pre(c): a check run first in the same transaction (records/signed.py sign).
    post(c, out): run last. The sign door's record, written by the core from typed values, or a check that answers None and adds no
    answer (a declared tool's like_open).
    rid: the caller's request id. A write that committed under it is answered again from its receipt, each answer marked replayed, and
    never applied twice; the same id with something else sent is 409 request_reused.
    dry: every op runs and is judged as it would be, then all of it rolls back; the answers are marked dry_run.
    sent: the hash kept with the receipt, when the caller already probed the id with it; else the tool call's or the ops' (request()).
    make: make(c) gives the ops, in the write's own transaction, after a resend's receipt is looked for and before any other lock
    (records/apply.py: its diff is read where it is written); ops is then [] and all else is as for any batch."""
    if not isinstance(ops, list) or not all(isinstance(o, dict) for o in ops): raise errors.Fail(400, "every op is a JSON object")
    rid, dry, sent = requests.request(rid, dry, ops, sent)
    ops = kinds.named_kinds(ops)                           # link kinds by name, as brain_link takes them
    # Optional caller-local validation sees the actual effects within the transaction.
    validate_effects = getattr(context.AGENT, "validate_effects", None)
    above.counters.gate(ops)  # one check for each usage fact (server/counters.py)
    # A single usage fact is written together with others on its node (records/grouped_writes.py). Never with a request id, a dry run or a
    # post, and never a task's: its write stays in its own transaction.
    if not validate_effects and not make and not rid and not dry and not post and not getattr(context.AGENT, "bound", None) and not getattr(context.AGENT, "limited", None) and not getattr(context.AGENT, "elevated", None) and grouped_writes.wants(ops, pre): return [grouped_writes.submit(caller, ops[0])]
    for n in range(STARTS):
        try: return _write(caller, ops, pre, post, rid, dry, sent, make, account_folders, validate_effects, alone=n > 0)
        except Again as e: last = e
    raise errors.Fail(503, "other writes changed the same records at the same time: retry", reason="deadlock") from last


def _write(caller, ops, pre, post, rid, dry, sent, make, account_folders, validate_effects, alone):
    """write() once, in one transaction; Again when it is to be begun anew"""
    names = []
    try:
        with transaction.tx(caller) as c:
            if rid:
                kept = requests.replayed(c, rid, sent)
                if kept is not None: return kept
            if make: ops = kinds.named_kinds(make(c))  # apply gives kinds as numbers, so this reads nothing
            if validate_effects:
                filings = budget.new_filings(ops, account_folders) if account_folders else {}
                other = [op for i, op in enumerate(ops) if i not in filings]
                if above.declared_tools.grant_ops(other) or any(op.get("op") == "install" for op in ops):
                    raise errors.Fail(403, "this session cannot change access")
                # Take shared locks before the first write, in the same order as core_write_locks.
                c.execute("SELECT pg_advisory_xact_lock_shared(7001)")
                if not filings:
                    c.execute("SELECT pg_advisory_xact_lock_shared(7005)")
            kinds.write_locks(c, ops, alone)  # every lock of this write, first and in one order: no two writes wait in a circle
            if pre: pre(c)
            refs, out = {}, []
            opn = context.fenced(caller)  # an open session writing as itself, not stepped up (request/context.py)
            for i, a in enumerate(ops):
                f = operations.OPS.get(a.get("op"))
                if not f: raise errors.Fail(400, "unknown op %r" % a.get("op"))
                if f is operations.op_begin and i: raise errors.Fail(400, "a batch's first op only, once")
                if opn: budget.open_guard(c, str(caller), a, refs)
                try:
                    r, nm = f(c, a, refs); names = nm; out.append(r)
                except errors.Fail as fl:
                    if len(ops) > 1 and fl.status and "op" not in fl.extra:
                        fl.extra["op"] = i                   # which op of the batch refused, counted from 0
                        if fl.msg.startswith("an edit of "): fl.msg = "op %d: %s" % (i, fl.msg)   # an edit with no rev
                    raise
                except psycopg.Error:
                    keys = ("dst",) if a.get("op") == "link" and a.get("kind") in ("see", "change", 2, 3) else ("id", "src", "dst", "node")
                    made = {str(v) for v in refs.values()} | {str(x["id"]) for x in out if isinstance(x, dict) and x.get("id")}   # nodes this batch
                    # created or named, by `as` or by key: refused with the core's own text, not 404 (gone after the rollback, never unseen)
                    names = [n for n in (str(transaction.as_id(refs, a[k])) for k in keys if a.get(k)) if n not in made]   # a grant's holder need not be visible to the granter
                    raise
            above.declared_tools.after_write(c, caller, ops, refs, out)  # before commit: refuses a Tool that could not run, and a grant operation in a shared tool
            budget.budget(c, caller, ops, out)
            budget.connector_record(c, str(caller), refs.get(budget.FILED))
            if post:                                 # a post that answers None is a check only: it adds no answer
                r = post(c, out)
                if r is not None: out.append(r)
            if validate_effects:
                for i, j in filings.items():
                    if (out[j].get("existing") or out[i].get("existing") or out[j]["rev"] != 1
                            or str(out[i]["src"]) != str(out[j]["id"])
                            or str(out[i]["dst"]) != ops[i]["dst"] or out[i]["kind"] != "in"):
                        raise errors.Fail(403, "filing requires a new record in this account")
                if not dry:
                    validate_effects(c, caller, ops, refs, out, frozenset(filings))
            if dry:
                c.execute("SET CONSTRAINTS public.b2_node_filed IMMEDIATE")   # what the end of the transaction would refuse
                raise Dry(out)
            if rid: c.execute("SELECT core_receipt(%s, %s, %s::jsonb)", (rid, sent, json.dumps(out)))   # a twin that committed first: 23505 on receipt_once
        # committed: a node or link written here may move a tool list; this process's kept tools/list answers are dropped now, so a
        # caller reads its own write at once (other processes: at the change listener's next tick, as their streams do)
        if any(a.get("op") != "fact" for a in ops): above.tool_list.tools_written()
        return out
    except Dry as d:
        return [dict(x, dry_run=True) if isinstance(x, dict) else x for x in d.out]
    except operations.Existing as e:
        if e.learn and not dry: records_keys.learn_key(caller, *e.learn)  # its own transaction: the batch's writes are gone; a dry run keeps nothing
        return [dict(e.ans, dry_run=True) if dry else e.ans]
    except errors.Fail as f:
        if f.status == 0: raise transaction.refused(caller, f.extra["id"]) from f
        raise
    except psycopg.Error as e:
        if getattr(e, "sqlstate", None) in ("40001", "40P01"): raise Again() from e   # a deadlock is begun again too, alone
        if rid and requests.twin(e):
            with transaction.tx(caller) as c: kept = requests.replayed(c, rid, sent)  # the twin's receipt; none: the refusal stands
            if kept is not None: return kept
        if context.fenced(caller): write_rules.stricter(context.session_class(caller), e, budget.OPEN_OUT)
        raise errors.db_fail(e, caller, names) from e
