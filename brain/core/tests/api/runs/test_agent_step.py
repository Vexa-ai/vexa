"""The agent step (runs/agent_step.py, agent/model_loop.py): what it refuses before a model is asked, what a run may call and write, whose sight
bounds what the model is told, and that turns and cost end it. The database, the tools and the broker are stand-ins."""

import contextlib
import io
import json
import os
import sys
import urllib.error

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api import ports
from core.api.connections import broker
from core.api.records import find, nodes
from core.api.request import context, errors, transaction
from core.api.runs import needs_above, loading, outcomes, step_kinds
from core.api.runs.step_kinds import run as steps_run
from core.api.runs import agent_step as agent_step
from core.api.agent import model_loop as agent_turns
from core.tests import client
from core.tests.api import stand_in  # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks()
BOT, ANA, NOTE, HIDDEN, ITEM, GRANT = ("%d" % n * 8 + "-1111-4111-8111-111111111111" for n in (1, 2, 3, 4, 5, 6))
STEP = {"action": "agent", "prompt": "Summarise.", "tools": ["read_note", "set_summary"], "model": "fast", "as": ANA,
        "budget": {"turns": 4, "cents": 5}, "writes": ["Note"]}


def said(text=None, call=None, cost=1000):
    block = {"type": "text", "text": text} if call is None else {"type": "tool_use", "id": "t1", "name": "brain_mcp", "input": call}
    return {"content": [block], "usage": {"model": "m", "input_tokens": 1, "output_tokens": 1, "micro_usd": cost}, "stop_reason": "end_turn" if call is None else "tool_use"}


def use(name, **args): return {"method": "tools/call", "name": name, "arguments": args}


PROFILE = {"by": ANA, "body": json.dumps({"kind": "ModelProfile", "role": "fast", "connection": "c1", "model": "m1"})}


class Cursor:
    """the read of a write's transaction: the kinds of the records it changed"""
    kinds = ("Note",)
    def execute(s, sql, args=()): s.rows = [(k,) for k in s.kinds]; return s
    def fetchall(s): return s.rows


class World:
    """one run of the step over stand-ins: what the model answers in turn, and what each person may see"""
    def __init__(s, answers, seen=None, granted=True, audience=True, on=True, context=None):
        s.answers, s.sent, s.ran, s.facts = list(answers), [], [], []
        s.seen = seen or {BOT: {NOTE, HIDDEN}, ANA: {NOTE}}
        s.granted, s.audience, s.on, s.context = granted, audience, on, context or {}
        s.away = 0   # how many reads as the person are refused for now, once a tool ran

    def open(s, request, timeout):
        s.sent.append(json.loads(request.data)); a = s.answers.pop(0)
        if isinstance(a, tuple): raise urllib.error.HTTPError("http://broker.test/own", a[0], "no", {}, io.BytesIO(json.dumps(a[1]).encode()))
        return contextlib.closing(io.BytesIO(json.dumps({"status": "ok", "answer": a}).encode()))

    def call_tool(s, me, name, args, session=None, guard=None):
        if args.get("id") == "refused": raise errors.Fail(409, "a record named Secret has this key")
        writes = name in ("set_summary", "outside_kind")
        guard(name, {}, [{"op": "edit", "id": NOTE}] if writes else [{"op": "get_node"}], None)
        s.ran.append((me, name))
        if writes: agent_step.context.AGENT.validate_effects(Cursor(), me, [{"op": "edit", "id": NOTE}], {}, [{"id": NOTE, "rev": 2}])
        return {"results": [{"id": args.get("id", NOTE), "body": {"text": "words", "api_key": "k"}}]} if args.get("id") != "count" else {"total": 3}

    def node(s, who, x, *_):
        if x == ITEM: return {"id": ITEM, "at": "2030-01-01T00:00:00+00:00"}
        if s.ran and who == ANA and s.away: s.away -= 1; raise errors.Fail(503, "busy, retry")
        return {"id": x} if x in s.seen.get(who, ()) else None

    def check_grant(s, person, connection, call, me):
        if not s.granted: raise outcomes.Refused("no grant from this person for this automation on model")
        return GRANT

    def run(s, step=None, writes_kind=("Note",), before=None):
        context.LOCAL.hands = before
        tools = {n: ({"vouched": True},) for n in ("read_note", "set_summary", "other_tool")}
        w = type("W", (), {"op": BOT, "wid": BOT, "check_grant": lambda _s, *a: s.check_grant(*a), "wrote": lambda _s, ctx, cause, *a: cause})()
        listed = {"tools": [{"name": n, "description": n, "inputSchema": {}} for n in list(tools) + ["get_node", "find"]]}
        with swapped(agent_step, ON=s.on), swapped(nodes, node_or_none=s.node, audience_allows=lambda *_: s.audience), \
                swapped(transaction, tx=lambda *_a, **_k: contextlib.nullcontext(Cursor())), swapped(loading, record=lambda _w, on, body, _c: s.facts.append((on, body))), \
                swapped(find, find=lambda who, _q: {"results": [PROFILE]}), swapped(broker, signed=lambda path, body: type("R", (), {"data": json.dumps(body).encode()})()), swapped(Cursor, kinds=writes_kind), \
                swapped(needs_above, declared_tools=stand(declared=lambda me: tools), tool_list=stand(tools_list=lambda me: listed), tool_call=stand(call_tool=s.call_tool),
                        tool_reads=stand(is_read_tool=lambda ops: ops[0]["op"] == "get_node"), tool_session=stand(new_session=lambda me: "s", open_in_session=lambda *a: None)):
            was = ports.instead(broker=s)
            ctx = {"record": {"author": ANA, "text": "read this"}, "node": NOTE, "seen": [], "answer": {"text": "from before"}, **s.context}
            try: agent_step.AgentStep.agent(w, 0, dict(STEP, on=NOTE, **(step or {})), ctx, {"run_as": BOT}, "a", ITEM, {}); return ctx["answer"]["text"]
            except (outcomes.Refused, outcomes.Failed) as e: return "%s: %s" % (type(e).__name__, e)
            finally: ports.use(was)

    def told(s): return json.loads(s.sent[-1]["args"]["messages"][-1]["content"][0]["content"])


def stand(**names): return type("Stand", (), {k: staticmethod(v) for k, v in names.items()})


@contextlib.contextmanager
def swapped(where, **names):
    was = {k: getattr(where, k) for k in names}
    for k, v in names.items(): setattr(where, k, v)
    try: yield
    finally:
        for k, v in was.items(): setattr(where, k, v)


w = World([said("Done.")], on=False)
C.add("switched off: refused, and no model is asked", "switched off" in w.run() and not w.sent, w.sent)
w = World([said("Done.")], granted=False)
C.add("a person who gave no Grant: refused, and no model is asked", "no grant" in w.run() and not w.sent, w.sent)
w = World([said("Done.")], seen={BOT: {NOTE}, ANA: set()})
C.add("a record the person may not see: refused, and no model is asked", w.run().startswith("Refused") and not w.sent, w.sent)
w = World([said("Done.")]); got = w.run()
sent = w.sent[0]
C.add("the last words are the step's answer", got == "Done.", got)
C.add("one call: as the person, on their connection, with the Grant and the money that is left",
      (sent["as"], sent["record"], sent["call"], sent["args"]["grant"], sent["args"]["automation"], sent["args"]["most_micro_usd"]) == (ANA, "c1", "agent", GRANT, BOT, 50000), sent)
C.add("what it cost is a fact on the work item", w.facts == [(ITEM, {"kind": "agent_run", "step": 0, "ended": "end_turn", "turns": 1, "micro_usd": 1000})], w.facts)
w = World([said("Done.")]); C.add("a role nobody chose a model for: refused", "no model for this role" in w.run({"model": "slow"}) and not w.sent, w.sent)

w = World([said(call={"method": "tools/list"}), said("Done.")]); w.run()
C.add("the model is shown the named tools and no other", [t["name"] for t in w.told()["tools"]] == ["read_note", "set_summary"], w.told())
for name in ("other_tool", "find", "get_node"):
    w = World([said(call=use(name)), said("Done.")]); w.run()
    C.add("a tool that is not named is not run: " + name, not w.ran and "no such tool" in w.told()["error"], w.told())
w = World([said(call=use("read_note", id=NOTE)), said("Done.")]); w.run()
C.add("a tool runs as the automation's identity", w.ran == [(BOT, "read_note")], w.ran)
C.add("a field that holds a key is not told to the model", w.told()["results"][0]["body"] == {"text": "words"}, w.told())
w = World([said(call=use("read_note", id=HIDDEN)), said("Done.")]); w.run()
C.add("what the person may not see is not told to their model", "may not see" in w.told().get("error", ""), w.told())
w = World([said(call=use("read_note", id="count")), said("Done.")]); w.run()
C.add("a count over records the person may not see is not told either", "may not see" in w.told().get("error", ""), w.told())

w = World([said(call=use("set_summary")), said("Done.")]); got = w.run()
C.add("a write of a named kind is made", got == "Done." and w.ran == [(BOT, "set_summary")] and "error" not in w.told(), w.told())
w = World([said(call=use("set_summary")), said("Done.")]); w.run(writes_kind=("Task",))
C.add("a write of another kind is refused in its transaction", w.told().get("status") == 403, w.told())
w = World([said(call=use("set_summary")), said("Done.")]); w.run(writes_kind=())
C.add("a changed record that cannot be read is refused", w.told().get("status") == 403, w.told())
w = World([said(call=use("set_summary")), said("Done.")], audience=False); w.run()
C.add("a write that more people may see than what was read is refused", w.told().get("status") == 403, w.told())
w = World([said(call=use("set_summary")), said("Done.")]); w.run({"writes": []})
C.add("a step that writes nothing runs no tool that writes", not w.ran and w.told().get("status") == 403, w.told())
w = World([said(call=use("set_summary", dry_run=True)), said("Done.")]); w.run()
C.add("a trial write is not for a run", not w.ran and "dry_run" in w.told()["error"], w.told())
C.add("nothing of the check stays on the thread", not hasattr(agent_step.context.AGENT, "validate_effects"))

w = World([said(call=use("set_summary", id=HIDDEN)), said("Done.")]); w.run()
C.add("what a write answers is told only when the person may see it", w.told() == {"done": True}, w.told())
w = World([said(call=use("read_note", id=NOTE)), said("Done.")]); w.away = 1; got = w.run()
C.add("what the person is not known to see now is not told, and the run goes on", got == "Done." and "cannot be checked now" in w.told().get("error", ""), (got, w.told()))
w = World([said(call=use("read_note", id="refused")), said("Done.")]); w.run()
C.add("a tool's refusal is told without its words", w.told() == {"error": "the tool refused", "status": 409}, w.told())

# what is said in the run after the model has spoken
w = World([said("Done.")]); w.run({"prompt": {"copy": "record.text"}})
C.add("a prompt copied from the record is asked", "read this" in json.dumps(w.sent[0]), w.sent)
w = World([said("Done.")]); got = w.run({"prompt": {"copy": "answer.text"}})
C.add("a prompt copied from an answer that names no record: refused", "may not see" in got and not w.sent, got)
w = World([said("Done.")], context={"failure": {"reason": "a service's own words"}}); got = w.run({"prompt": {"copy": "failure.reason"}})
C.add("a prompt copied from why a step failed: refused, a service may have said it", "may not see" in got and not w.sent, got)
w = World([said(call=use("read_note", id=NOTE)), said("Done.")]); w.run(); first = context.LOCAL.hands
C.add("the run keeps what its model has read", first is not None and first.told == {NOTE} and not first.counted, first)
w = World([said("Done.")]); got = w.run({"prompt": {"copy": "answer.text"}}, before=first)
C.add("the words of the agent step before it may be the next one's prompt", got == "Done." and context.LOCAL.hands.told == {NOTE}, got)
first.told.add(HIDDEN); w = World([said("Done.")]); got = w.run({"prompt": {"copy": "answer.text"}}, before=first)
C.add("...unless it had read what this person may not see", "may not see" in got and not w.sent, got)


def later(audience):
    """a step's write after the agent's: ('' or the refusal, what the audience was asked)"""
    asked = []
    def write(caller, ops, pre=None):
        context.AGENT.validate_effects(Cursor(), caller, ops, {}, [{"id": HIDDEN, "rev": 1}]); return [{"id": HIDDEN, "rev": 1}]
    with swapped(step_kinds.batch, write=write), swapped(nodes, audience_allows=lambda _c, told, changed, counted: asked.append((set(told), set(changed), counted)) or audience):
        context.LOCAL.run_as, context.LOCAL.applied, context.LOCAL.hands = BOT, 0, first
        try: step_kinds.act(BOT, [{"op": "node", "body": {"kind": "Task"}}]); return "", asked
        except errors.Fail as f: return f.msg, asked
        finally: context.LOCAL.run_as = context.LOCAL.hands = None


got = later(True); C.add("a later write is judged by all the model has read", got == ("", [({NOTE, HIDDEN}, {HIDDEN}, False)]), got)
got = later(False); C.add("...and refused when more people may see it", "more people may see" in got[0], got)
C.add("no step's check stays on the thread", not hasattr(context.AGENT, "validate_effects"))


class Outside(steps_run.RunSteps):
    def __init__(s): s.ran = []
    def step_once(s, i, st, *_a): s.ran.append(st["action"]); return {}


def after(*made):
    context.LOCAL.hands = agent_step.Hands.__new__(agent_step.Hands); context.LOCAL.hands.words = {"answer"}; o = Outside()
    try:
        for st in made: o.step(0, st, {}, {}, "a", ITEM, {})
        return o.ran
    except outcomes.Refused as e: return str(e)
    finally: context.LOCAL.hands = None


ASK = {"action": "request", "connection": "c", "call": "x", "args": {"q": {"copy": "answer.text"}}}
C.add("what a model wrote is not sent outside", "not sent outside" in str(after(ASK)), after(ASK))
C.add("a request that copies nothing of it is made, and its own answer may go on", after(dict(ASK, args={}), ASK) == ["request", "request"], after(dict(ASK, args={}), ASK))

w = World([said(call=use("read_note"))] * 4); got = w.run()
C.add("the turns end it", "ended by turns" in got and len(w.sent) == 4, got)
w = World([said(call=use("read_note"), cost=50000)] * 4); got = w.run()
C.add("the money ends it", "ended by budget" in got and len(w.sent) == 1, got)
w = World([(409, {"status": "refused", "reason": "budget_exceeded"})]); got = w.run()
C.add("the broker's refusal is its word", got == "Refused: broker: model: budget_exceeded", got)
w = World([(503, {})]); got = w.run()
C.add("a broker that is away is a failure, not a refusal", got.startswith("Failed: broker: model:"), got)
long = agent_turns.turns(lambda m, n, left: said(call={}) if n == 0 else said(m[-1]["content"][0]["content"][-24:]), lambda _x: "x" * 20000, "p", 3, 5)
C.add("a long answer is cut, and says so", long["text"].endswith("[cut: ask for less]"), long)
C.done("agent step")
