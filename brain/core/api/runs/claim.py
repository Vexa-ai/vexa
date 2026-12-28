"""The doors to any queue of records, and the guard a run passes before it begins (the runs themselves: rows.py)."""

import datetime
import json

import psycopg

from core.api.language import automation_limits
from core.api.language import check
from core.api.language import forms
from core.api.records import nodes as records_nodes
from core.api.records import requests
from core.api.records import writers
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import chain as runs_chain
from core.api.runs import loading
from core.api.runs import state as runs_state
from core.api.runs import step_kinds as runs_steps

def claim(caller, a, rid=None, dry=False):
    """The queue's next item, held by a lease of `seconds`. in_order: never an item while an earlier one of the same order key is open, so
    several processes claim and the items of one key still run one at a time, as they were queued."""
    qn = transaction.U(a.get("queue"), "queue"); sec = a.get("seconds")
    if isinstance(sec, bool) or not isinstance(sec, int) or not 1 <= sec <= 3600:
        raise errors.Fail(400, "seconds is a whole number from 1 to 3600")
    def took(c):
        take = "SELECT item, lease, until FROM core_claim_in_order(%s, %s)" if a.get("in_order") is True else "SELECT item, lease, until FROM core_claim(%s, %s)"
        r = c.execute(take, (qn, a.get("seconds"))).fetchone()
        return {"item": str(r[0]), "lease": str(r[1]), "until": r[2].isoformat()} if r else None
    try: r = requests.once(caller, took, rid, dry, a)
    except psycopg.Error as e: raise errors.db_fail(e, caller, [qn]) from e
    if not r: return None
    item = records_nodes.get_node(caller, r["item"])
    return dict(r, body=item["body"], rev=item["rev"])


def done(caller, a, rid=None, dry=False):
    item, lease = transaction.U(a.get("item"), "item"), transaction.U(a.get("lease"), "lease")
    if a.get("result") is not None and not isinstance(a.get("result"), dict): raise errors.Fail(400, "result is a JSON object")
    def fin(c):
        c.execute("SELECT core_done(%s, %s, %s::jsonb)", (item, lease, json.dumps(a.get("result") or {})))
        return {"item": item, "done": True}
    try: return requests.once(caller, fin, rid, dry, a)
    except psycopg.Error as e: raise errors.db_fail(e, caller, [item]) from e



def _before(a, b):
    """whether time a came before time b, each a datetime or an ISO text in any of its spellings; False when either is no time"""
    def when(x):
        if isinstance(x, datetime.datetime): return x.timestamp()
        try: return datetime.datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError): return None
    t, u = when(a), when(b)
    return t is not None and u is not None and t < u

class Claiming:

    def broker(s):
        """The hook writer's identity (the core setting broker_identity): hooks and grant activations count only from it. Unset, or the
        operator's or the worker's own identity: none."""
        b = s.vals.get("broker_identity")
        return b if isinstance(b, str) and forms.UUID.match(b) and b not in (s.op, s.wid) else None

    # claim, guard, run, done
    def hand(s, aid):
        """In whose name an automation is in force, and as whom its own records are read: the operator, or, for one that a group's package
        brought, the hand of that group"""
        return (s.autos.get(aid) or {}).get("hand") or s.op

    def declared(s, nid):
        """A record that the package of the run's automation brought, or None: written by the hand that put the automation in force"""
        hand = runs_steps.hand_of(s.op); n = records_nodes.node_or_none(hand, nid)
        return n if n and (loading.by_operator(n) if hand == s.op else n.get("by") == hand) else None

    def identity_problem(s, aid, run_as, sealed):
        """-> None, or why run_as is not the identity this automation may run as"""
        hand = s.hand(aid)   # the operator, or the hand of the group it is in force at
        if run_as != writers.identity_of(hand, aid) and (sealed or not s.shared(aid, run_as)):
            return "run_as is not the identity created with this automation"
        if sealed: return None
        idn = records_nodes.node_or_none(hand, run_as)
        if not idn or idn.get("by") != hand: return "the automation's identity does not exist (it is created with it, at automation-identity:<id>)"
        if idn.get("ended"): return "run_as has ended: an ended identity has no rights (C16), so nothing runs as it"
        return None

    def as_now(s, aid, hand):
        """The automation as it is at this moment -> (it, None), or (None, why it does not run)."""
        if hand:   # a group's is read whole again: out of the group with its package, or the group ended, it is not there
            a = next(iter(loading.at_groups(s.wid, aid)), None)
            if not a: return None, loading.UNINSTALLED
            why = loading.unfit(a); return (None, why) if why else (a, None)
        a = records_nodes.node_or_none(s.op, aid)
        if not a: return None, "the automation is not readable"
        if a.get("ended"): return None, loading.ENDED   # ended since the last load(): still in s.autos
        return a, None

    def guard(s, it, ib):
        if not it or not (it.get("by") == s.wid or (it.get("by") == s.op and _before(it.get("at"), s.since))):
            # the operator's items count only from before the worker's own identity was made
            return "the work item was not written by the worker"
        aid = str(ib.get("automation"))
        if aid not in s.autos: s.load()   # not among those loaded: read again before refusing
        if aid not in s.autos:   # load() skips an ended automation; get_node still reads it, with `ended`
            gone = records_nodes.node_or_none(s.op, aid)
            if gone and gone.get("ended"): return loading.ENDED
            # filed as an automation, listed by no live Setup
            if (s.over.get(aid) or (None, None))[1] == loading.UNINSTALLED: return loading.UNINSTALLED
            return "the automation is not one of worker:automations' (or no longer valid)"
        hand = s.autos[aid].get("hand"); a, why = s.as_now(aid, hand)
        if why: return why
        if a["rev"] != ib.get("automation_rev"):
            return "the automation changed after this item was queued (rev %s, queued at %s)" % (a["rev"], ib.get("automation_rev"))
        if not hand and not loading.by_operator(a): return "the automation's current revision was not written by the operator"
        why = check.check_automation(records_nodes.body_of(a))
        if why: return "the automation does not fit automation.v1: %s" % why
        sealed = check.is_sealed(records_nodes.body_of(a))
        why = s.identity_problem(aid, records_nodes.body_of(a)["run_as"], sealed)
        if why: return why
        d = ib.get("depth")
        if not forms.is_int(d) or d < 1: return "the item's depth %s is not a whole number of at least 1" % d
        ceils = {} if hand else loading.CEILS
        e, why = automation_limits.effective(records_nodes.body_of(a), loading.LIMS, ceils)
        why = why or automation_limits.within(records_nodes.body_of(a), loading.LIMS, ceils)
        if why: return "limits: %s" % why
        s.eff[aid] = e; context.LOCAL.eff = e   # run() takes this thread's limits, not another revision's
        if sealed:
            why = s.sealed(aid, records_nodes.body_of(a)["run_as"], runs_chain.item_cause(aid, a["rev"], it["id"], d, chain=ib.get("chain")))
            if why: return why
        # run() runs exactly the revision checked here: it is kept per thread, as a load() on another thread may replace s.autos
        s.autos[aid] = a; context.LOCAL.auto = a
        return None

    def shared(s, aid, me):
        """True when run_as (me) is the identity of another automation that lists this one: the node at the key automation-identity:<first>,
        made by the operator, or by the group's own hand (so nobody else lists), with the body {kind: Identity, automation: first, shared: [ids]} and aid among
        them. One identity then carries the Grants and rights of automations that do one piece of work together."""
        hand = s.hand(aid); n = records_nodes.node_or_none(hand, me)
        b = records_nodes.body_of(n) if n else {}
        first, lst = b.get("automation"), b.get("shared")
        return bool(n and n.get("by") == hand and b.get("kind") == "Identity" and isinstance(first, str) and forms.UUID.match(first)
                    and writers.identity_of(hand, first) == me and isinstance(lst, list) and aid in lst)
