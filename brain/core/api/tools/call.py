"""Calling a Tool: is it whole, does it fit, does a person say yes first. Only then is it done, in doing.py."""

from core.api.nodes import change_setting, yes
from core.api.nodes.asked import id_of, whole
from core.api.nodes.once import answered, hash_of, number_of
from core.api.request.outside import outside
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.tools import always_there, doing, general, names, session
from core.api.tools.inputs import check_inputs, refuse_wrong
from core.api.tools.list import look_at, names_in, part_of, tools_of, waits_for_yes, works_on


def call_tool(caller, name, inputs, request=None, open_rev=None, seen=None, group=None, first=None, open_node=None):
    """* Checks that it fits, and does its Steps in the caller's name. What only a person may confirm is kept and waits for their yes.

    open_rev: the version of the open Node that the caller saw. A Tool that changes that Node is not called without it.
    open_node: which one that is, from a person at the browser: no session says it for them.
    seen, group, first: from server/confirm.py alone. What the person saw when they said yes, the Group it was asked in, and what notes that yes in the
    same write."""
    pressed = caller.through == "confirm"
    if pressed != (seen is not None and first is not None):
        raise Refusal(403, "not_pressed", "Only the page where a person says yes does what waits for it.")
    if pressed:
        caller = caller._replace(group=group)
    if not isinstance(name, str):
        raise Refusal(400, "invalid", "The name of a Tool is a text.")
    inputs = {} if inputs is None else inputs
    if name == "call_tool":
        refuse_wrong(check_inputs({"input_schema": always_there.TOOLS[name][1]}, inputs))
        name, inputs, request, open_rev = inputs["name"], inputs.get("inputs", {}), inputs.get("request", request), inputs.get("open_rev", open_rev)
        if name in always_there.TOOLS:
            raise Refusal(400, "invalid", "This one is always there. Call it by its own name.")
    now = session.now_in(caller)
    if open_node is not None:
        if caller.session or pressed: raise Refusal(400, "invalid", "What is open here is known already: open is not said.")
        now = now._replace(open=id_of(open_node, "open"))
    job = session.job_of(caller, now)
    if name in always_there.TOOLS:
        return _call_general(caller, name, inputs, job, request, seen, first)

    tools = tools_of(caller)
    name, tool = names.found(*names_in(job, tools), name)
    part = part_of(job, tool, tools)
    refuse_wrong(check_inputs(tool.body, inputs))
    caller, sent = caller._replace(tool=tool.id), hash_of([tool.id, inputs])
    asks = waits_for_yes(tool, job, part) and not seen
    _refuse_for_the_session(caller, tool, asks)
    before = _was_asked_before(caller, tool, inputs, request, sent, asks)
    if before is not None:
        return before

    node = look_at(caller, (seen["open"] or {}).get("id") if seen else works_on(now, part, now.open), [tool.body])
    if seen:
        _refuse_changed(tool, node, seen)
    elif node and part is None:                 # a Tool of the job is for the job, which only this session has; whatever is open does not count there
        _refuse_unseen(tool, node, whole(open_rev, "open_rev", 1, 2**31 - 1))
    doing.refuse_misfit(tool, node)
    if asks:
        return _ask(caller, tool, inputs, node, request, sent)
    if tool.only_reads:
        return doing.do_reading(caller, tool, inputs, node, first)
    return doing.do_writing(caller, tool, inputs, node, part, request, sent, first)


def _call_general(caller, name, inputs, job, request, seen, first):
    """One of those that are always there. In a job that asks first, `write` waits for the person as every other change does."""
    refuse_wrong(check_inputs({"input_schema": always_there.TOOLS[name][1]}, inputs))
    if name in general.READS:
        return general.READS[name](caller, inputs)
    request = number_of(inputs.get("request", request))
    inputs = {field: value for field, value in inputs.items() if field != "request"}
    sent = hash_of([name, inputs])              # the same for whoever asks and for the page of the yes, so that whoever asked finds the answer
    if name == "change_setting":
        return _change_setting(caller, inputs, request, sent, seen, first)
    if first:
        wrote = general.write(caller, inputs, request, sent, first)
        doing.close_the_question(caller, wrote, request, sent, first)
        return wrote
    if inputs.get("try_only") or not (job and job.asks_first):
        return general.write(caller, inputs, request)
    stands = yes.how_it_stands(caller, request, sent) if request else None
    if stands and "done" in stands:
        return {"results": stands["done"], "again": True}
    return {"tool": name, **(stands or _keep_for_a_yes(caller, name, inputs, {"open": None}, request, sent))}


def _change_setting(caller, inputs, request, sent, seen, first):
    """An agent asks, and its person says yes."""
    if first:
        return change_setting.make(caller, inputs, request, sent, seen["was"], first)
    stands = yes.how_it_stands(caller, request, sent) if request else None
    if stands and "done" in stands:
        return {**stands["done"][0], "again": True}
    if stands is None:
        now = change_setting.look(caller, inputs)
        if change_setting.is_there(now, inputs):
            return {"key": inputs["key"], "at": now.at, "value": now.value, "already": True}
        stands = _keep_for_a_yes(caller, "change_setting", inputs, {"open": None, "was": now.seen()}, request, sent)
    return {"tool": "change_setting", **stands}


# ---- before anything is done

def _refuse_for_the_session(caller, tool, asks):
    """What it does to the session is asked before anything is written: else it would be written, and nobody would have the job. The page of the yes has no
    session, so what takes or ends a job cannot wait for one. What opens a Node needs none: a person at the browser opens what they made by themselves, and
    after a yes it is opened when whoever asked hears the answer. A key is for one job:
    with another it would lose its own, and could do nothing for the new one."""
    if tool.body.get("lease") == "take" and caller.through == "job":
        raise Refusal(409, "does_not_fit", "It takes a job, and this key is for the one it has.")
    if tool.body.get("lease") and asks:
        raise Refusal(409, "does_not_fit", "It takes or ends the job of a session, and that cannot wait for a yes.")
    if caller.session is None and tool.body.get("lease"):
        raise Refusal(400, "invalid", "It takes or ends a job. Begin a session first.")


def _was_asked_before(caller, tool, inputs, request, sent, asks):
    """The answer to this very request when it is not the first time, or None. Asked before all else: what was done then may be why it does not fit now."""
    if number_of(request) is None:
        return None
    with as_caller(caller) as base:
        done = answered(base, request, sent)
    stands = yes.how_it_stands(caller, request, sent) if asks and done is None else None
    if stands and "done" in stands:             # the person said yes, and it was done in their name: whoever asked hears what came of it
        done = stands["done"]
    if done is not None:
        return {**doing.and_then(caller, tool, inputs, None, done), "again": True}
    return {"tool": tool.id, **stands} if stands else None


def _refuse_changed(tool, node, seen):
    """The yes holds for exactly what the person saw: this Tool in this version, on this Node in this version."""
    if _as_seen(tool, node) != seen:
        raise Refusal(409, "changed", "It has changed since it was asked. Ask again.")


def _refuse_unseen(tool, node, open_rev):
    """The caller decided by what they read. Has somebody changed it since, or do they not say which version that was, then nothing is written over it."""
    if open_rev is None and tool.edits_open:
        raise Refusal(400, "invalid", "This Tool changes what is open. Say in open_rev which version of it you read: the rev that came with it.")
    if open_rev is not None and open_rev != node.rev:
        raise Refusal(409, "changed", "Somebody changed what is open since you read it. Read it again.", rev=node.rev)


def _as_seen(tool, node):
    return {"tool": tool.id, "rev": tool.rev, "open": {"id": node.id, "rev": node.rev} if node else None}


def _ask(caller, tool, inputs, node, request, sent):
    """Keeps the call for the person. A secret is kept nowhere, so a Tool that asks for one cannot wait."""
    if any(form.get("secret") for form in (tool.body.get("input_schema") or {}).get("properties", {}).values()):
        raise Refusal(409, "does_not_fit", "It asks for a secret, and what waits for a yes would have to keep it.")
    return {"tool": tool.id, **_keep_for_a_yes(caller, tool.id, inputs, _as_seen(tool, node), request, sent)}


def _keep_for_a_yes(caller, name, inputs, seen, request, sent):
    """All that call_tool is called with again when the person said yes. name: of a Tool of a Package its id, for in the person's own list the name may mean
    another."""
    does = {"name": name, "inputs": inputs, "seen": seen, "group": caller.group}
    return yes.ask(caller, request or outside().chance(16).hex(), "call_tool", does, sent)
