"""An agent run: one step for every agent, whatever package it comes from.

The package says what: the prompt, the tools, the model's role, the budget, whose agreement it runs under and what it may write. The
core says no: to a tool that is not named or that the automation's identity does not have, to a write of another kind, to any change of
who sees what, to a person who did not agree, to a call over the budget. Off unless BRAIN_AGENT_STEP is true.
"""

import datetime
import json
import os
import uuid

from core.api.connections import broker as connections_broker
from core.api.language import check
from core.api.language import forms
from core.api.language import values
from core.api.records import find as records_find
from core.api.records import nodes as records_nodes
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import needs_above
from core.api.agent import answers as agent_answers
from core.api.agent import model_loop as agent_turns
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import step_kinds as runs_steps

ON = os.environ.get("BRAIN_AGENT_STEP", "") == "true"
CONNECTION, CALL = "model", "agent"   # what a person's Grant names, when an automation may use their model
KINDS = """SELECT coalesce(CASE WHEN left(ltrim(body), 1) = '{' AND pg_input_is_valid(body, 'jsonb') THEN body::jsonb->>'kind' END, '')
  FROM node WHERE id = ANY(%s::uuid[])"""
PROFILES = {"kind": ["ModelProfile"], "lim": ["100"], "body_bytes": ["4096"], "fields": ["kind,role,connection,model"]}   # selection keeps their own
READS = ("get_node", "get_nodes")     # the only calls that no package declares and a step may name


class AgentStep:

    def agent(s, i, st, ctx, ab, aid, item, cause):
        """the step: the model works on one record with the declared tools; its last words are answer.text for the steps after it"""
        if not ON: raise outcomes.Refused("agent: agent steps are switched off")
        me = ab["run_as"]; on = runs_steps.resolve(st.get("on", "record"), ctx, s.op)
        person = _person(st, ctx, me)
        ok, words = values.value(st["prompt"], ctx)
        if not ok or not isinstance(words, str) or not words.strip(): raise outcomes.Refused("agent: the prompt's path is missing")
        if len(words) > 4000: raise outcomes.Refused("agent: the prompt is over 4000 characters")
        def still():
            """read again before each turn: the run still holds its item, the person's Grant stands, and both may still see the record"""
            if runs_steps.lease_lost(): raise outcomes.Refused(runs_steps.LOST)
            grant = s.check_grant(person, CONNECTION, CALL, me) if person != me else None
            for who in {person, me}:
                n = records_nodes.node_or_none(who, on)
                if not n or n.get("ended"): raise outcomes.Refused("agent: run_as or the person may not see the record of the step")
            return grant
        runs_steps.patient(still)
        hands = Hands(me, person, on, st["tools"], st["writes"], getattr(context.LOCAL, "hands", None))
        hands.prompted(st["prompt"], ctx)
        profile = _profile(person, st["model"])
        if not profile: raise outcomes.Refused("agent: the person has chosen no model for this role")
        made = runs_steps.patient(lambda: records_nodes.node_or_none(s.wid, item))
        if not made: raise outcomes.Refused("agent: the work item is not there")
        job = str(uuid.uuid5(connections_broker.NS, "%s/%d/agent" % (item, i)))
        hands.cause = lambda name, args: s.wrote(ctx, cause, aid, on, ["agent", name, args])
        def ask(messages, n, left):
            grant = runs_steps.patient(still)
            try:
                return connections_broker.model_call(person, profile[0], dict(job=job, created=_text(made["at"]), model=profile[1], messages=messages,
                                                     max_tokens=1024, round=n, most_micro_usd=left, **({"grant": grant, "automation": me} if grant else {})))
            except connections_broker.ModelRefused as e: raise outcomes.Refused("broker: model: %s" % e) from e
            except connections_broker.NoBroker as e: raise outcomes.Refused("broker: model: %s" % e) from e
            except (OSError, ValueError, KeyError) as e: raise outcomes.Failed("broker: model: %s" % type(e).__name__) from e
        got = agent_turns.turns(ask, hands.use, "Record: %s\n\n%s" % (on, words), st["budget"]["turns"], st["budget"]["cents"])
        loading.record(s.wid, item, {"kind": "agent_run", "step": i, "ended": got["why"], "turns": got["turns"], "micro_usd": got["micro_usd"]}, cause)
        if got["why"] != "end_turn": raise outcomes.Refused("agent: ended by %s, not by its own word" % got["why"])
        context.LOCAL.hands = hands   # from here on every step of this run is held to what the model read
        ctx["answer"] = {"text": got["text"], "turns": got["turns"], "micro_usd": got["micro_usd"]}


def _text(at): return at.isoformat() if isinstance(at, datetime.datetime) else str(at)


def _person(st, ctx, me):
    """whose model it is: the automation's own identity, or a person, who must have agreed (their Grant to this identity)"""
    if st["as"] == "self": return str(me)
    ok, p = values.value(st["as"], ctx) if values.is_copy(st["as"]) else (True, st["as"])
    if not ok or not isinstance(p, str) or not forms.UUID.match(p): raise outcomes.Refused("as names no person")
    return p


def _profile(person, role):
    """(connection, model) the person chose for this role, or None"""
    return agent_answers.selection(records_find.find(person, PROFILES)["results"], person, role)


class Own(errors.Fail):
    """a refusal in this file's own words, which tell of no record"""


class Hands:
    """The tools of one run: named by the step and had by the automation's identity, never more. What a tool answers goes to a model on the
    person's key, so only what that person may see too is passed on."""
    def __init__(s, me, person, on, names, kinds, before=None):
        s.me, s.person, s.names, s.kinds = me, person, tuple(names), frozenset(kinds)
        s.cause = lambda name, args: None
        s.told, s.counted = {str(on)}, False   # the records the model has read, and whether it read an answer that names none
        s.before = before                      # the run's agent step before this one
        s.words = {"answer"}                   # where its last words are in the run: the last answer, and the names steps saved them under
        if before: s.told |= before.told; s.counted = before.counted; s.words |= before.words
        s.session = needs_above.tool_session.new_session(me); needs_above.tool_session.open_in_session(me, s.session, on)

    def prompted(s, prompt, ctx):
        """the prompt is read too: the record it is copied from counts as told, and the person must see all that is told so far"""
        for root in ("record", "prev", "fact"):
            if check.copies(prompt, root) and ctx.get("node"): s.told.add(str(ctx["node"]))
        # an answer from outside the brain names no record, as a count; what the step before saved, and why a step failed, may be one of those too
        if check.copies(prompt, "steps") or check.copies(prompt, "failure") or (check.copies(prompt, "answer") and not (s.before and "answer" in s.before.words)): s.counted = True
        if s.person != s.me and (s.counted or any(records_nodes.node_or_none(s.person, x) is None for x in sorted(s.told))):
            raise outcomes.Refused("agent: the prompt holds something the person this run is for may not see")

    def said_in(s, step):
        """a step, as it is written, copies what the model wrote"""
        return any(check.copies(step, w) for w in s.words)

    def offered(s):
        """what the model is shown, read at each turn: a tool that is taken away is gone at once"""
        landed = needs_above.declared_tools.declared(s.me)
        return [t for t in needs_above.tool_list.tools_list(s.me)["tools"]
                if t["name"] in s.names and (t["name"] in READS or (t["name"] in landed and landed[t["name"]][0].get("vouched")))]

    def use(s, asked):
        """one request of the model: tools/list, or tools/call with a name and its arguments. A refusal is told to it in words."""
        shown = {t["name"]: t for t in s.offered()}
        if asked.get("method") == "tools/list":
            return {"tools": [{k: t[k] for k in ("name", "description", "inputSchema") if k in t} for t in shown.values()]}
        name, args = asked.get("name"), asked.get("arguments", {})
        if asked.get("method") != "tools/call" or not isinstance(args, dict): return {"error": "ask for tools/list or tools/call"}
        if not isinstance(name, str) or name not in shown: return {"error": "this run has no such tool"}
        if {"request_id", "dry_run"} & set(args): return {"error": "request_id and dry_run are not for this run"}
        try: return s.passed_on(s.call(name, args))
        except Own as f: return {"error": f.msg, "status": f.status}
        except errors.Fail as f:               # its words may tell of a record that the person may not see
            return {"error": f.msg if s.person == s.me else "the tool refused", "status": f.status}

    def call(s, name, args):
        """the call as the automation's identity; its write is judged in its own transaction and carries the run's cause"""
        s.wrote = False
        context.AGENT.v = "worker"; context.AGENT.validate_effects = s.judge
        try: return needs_above.tool_call.call_tool(s.me, name, args, session=s.session, guard=lambda _n, _t, ops, _o: s.guard(name, args, ops))
        finally:
            context.LOCAL.cause = None
            del context.AGENT.validate_effects

    def guard(s, name, args, ops):
        """before the call runs: a tool that writes needs a step that may write; the same write twice in one chain is a loop"""
        if ops is None or needs_above.tool_reads.is_read_tool(ops): return
        if not s.kinds: raise Own(403, "this run only reads")
        context.LOCAL.cause = json.dumps(s.cause(name, args)); s.wrote = True

    def judge(s, c, _caller, ops, refs, results, _filings=frozenset()):
        """in the write's own transaction, before its commit: every record it changed is of a kind the step names, and nobody sees it who may not
        see what the model has read"""
        changed = s.changed(ops, refs, results)
        kinds = [k for k, in c.execute(KINDS, (sorted(changed),)).fetchall()]
        if len(kinds) != len(changed) or not set(kinds) <= s.kinds: raise Own(403, "this run may write only %s" % ", ".join(sorted(s.kinds)))
        s.bounded(c, changed)

    @staticmethod
    def changed(ops, refs, results):
        """the records a write changed: a link's own side, else the record written"""
        out = set()
        for op, r in zip(ops, results, strict=False):
            if op["op"] in ("link", "unlink"): out.add(str(transaction.R(refs, op["src"])))
            else: out.add(str(r.get("node") or r["id"]))
        return out

    def bounded(s, c, changed):
        if not records_nodes.audience_allows(c, s.told, changed, s.counted):
            raise Own(403, "more people may see that record than what this run has read")

    def later(s, c, _caller, ops, refs, results, _filings=frozenset()):
        """judge() for the steps after the agent's: of any kind, for the package wrote the step, but seen by nobody who may not see what was read"""
        s.bounded(c, s.changed(ops, refs, results))

    def shown(s, nid):
        """The person is known to see the record: True or False; None when the read was refused for now, which is not known, so the
        answer is withheld all the same."""
        try: return records_nodes.node_or_none(s.person, nid) is not None
        except errors.Fail as f: return None if errors.for_now(f) else False

    def passed_on(s, value):
        """the answer as the model gets it: whole when the person sees every record in it, else withheld"""
        ids = set(agent_answers.record_ids(value))
        if s.wrote:
            seen = s.person == s.me or all(s.shown(x) for x in sorted(ids))
            return agent_answers.public_result(value) if seen else {"done": True}
        if s.person != s.me:
            known = []
            for x in sorted(ids):   # the first record the person may not see decides: no read after it
                known.append(s.shown(x))
                if known[-1] is False: break
            if ids and None in known and False not in known:
                return {"error": "the records in this answer cannot be checked now; this answer is not given, try again later"}
            if not ids or not all(known): return {"error": "the answer holds something the person this run is for may not see"}
        s.told |= ids; s.counted = s.counted or not ids
        return agent_answers.public_result(value)
