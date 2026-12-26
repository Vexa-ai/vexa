"""The model's turns over the brain's own tools: ask the model, run the one tool it names, give the result back."""
import json
import logging

from core.api.runs.agent_answers import public_result
from core.api.runs.agent.model_door import ListenerRefused, signed


class Proposal(Exception):
    """A change the model asked for. It is shown to the person, not made."""


class TryAgain(Exception):
    """A call of the model that did nothing: its code for the log, and what the model is told so that it can go on."""


ANSWER_MAX = 16000      # characters of one tool answer the model is shown
KNOWN = ("no_such_tool", "tool_failed", "answer_long", "too_early", "not_read", "receipt_wrong", "stale_revision", "not_allowed", "dry_run")
MISTAKES_MAX = 12       # calls of one task that came to nothing; the next one stops it
REMINDERS_MAX = 2       # times a task that ends its turn too early is asked to go on


def as_shown(value):
    return json.dumps(public_result(value), ensure_ascii=False, default=str)


def too_long(name, size):
    return (f"{str(name)[:80]} answered with {size} characters. At most {ANSWER_MAX} can be shown, so none of it is. Ask for less: fewer "
            "fields, fewer records, or one part at a time.")


def brain_tool(core, request, rpc, steps, proposal):
    """One request of the model to the brain's MCP: tools/list, searched and paged, or one tools/call."""
    value = {"error": "Unavailable. Check tools/list for the current tool and its schema."}
    offered = {t["name"]: t for t in rpc()}
    if request.get("method") == "tools/list":
        query = str(request.get("query", "")).casefold()
        offset = request.get("offset", 0)
        offset = offset if type(offset) is int and offset >= 0 else 0
        matches = [{k:t[k] for k in ("name","description","inputSchema") if k in t}
                   for t in offered.values() if query in (t["name"]+" "+t.get("description","")).casefold()]
        value = {"tools": matches[offset:offset+6], "total": len(matches)}
        steps.append("Listed Brain tools")
    elif request.get("method") == "tools/call" and isinstance(request.get("arguments", {}), dict):
        try:
            name, args = core.mcp.unwrap(request.get("name"), request.get("arguments", {}))
            if not proposal and name not in offered:
                raise TryAgain("no_such_tool", f"{str(name)[:80]} is not a tool you can call. Find its name and schema with tools/list.")
            if name in offered and (not proposal or not {"request_id", "dry_run", "submission"}.intersection(args)):
                value = rpc(name, args)
                steps.append(("Read · " if proposal else "MCP · ") + name)
        except core.Fail as error:
            if not proposal:
                raise TryAgain("tool_failed", f"{str(request.get('name'))[:80]} did not answer. Check its arguments with tools/list. Read a "
                               "record again before you repeat a change to it.") from error
            steps.append("Unavailable")
    return value


def model_loop(core, identity, params, prompt, check, consent, rpc, progress, activity, steps,
               *, proposal=None, search=None, unfinished=None, spent=None):
    """Both entry points run the same model turn, MCP discovery and resolved tool calls.

    A task has no person to answer a model that errs or stops halfway. A call that came to nothing goes back to the model with what it
    may do. A turn that ends before `unfinished()` is None gets that text and goes on. Both are counted, so a task ends.
    `spent` gets the usage of each answer.
    """
    messages = [{"role": "user", "content": prompt}]
    mistakes = reminders = 0

    def add(call, content):
        messages.extend([{"role":"assistant", "content":[call]}, {"role":"user","content":[
            {"type":"tool_result","tool_use_id":call["id"],"content":content}]}])

    while True:
        check()
        answer = signed(*identity, messages=messages, max_tokens=1024, round=len(messages)//2,
                        progress=progress, **params)
        if spent:
            spent(answer.get("usage"))
        if answer.get("stop_reason") != "tool_use":
            left = unfinished(answer.get("stop_reason")) if unfinished else None
            if not left:
                return answer
            code, words, tool = left
            if reminders == REMINDERS_MAX:
                raise ListenerRefused(code)
            reminders += 1
            logging.warning("MCP task goes on: %s", code)
            # The broker takes a conversation of tool calls and their results only, so the host makes the next call itself.
            call = {"type":"tool_use", "id":f"host_{reminders}", "name":"brain_mcp", "input":{"method":"tools/list", "query":tool}}
            consent()
            shown = as_shown(dict(brain_tool(core, call["input"], rpc, steps, proposal), host=words))
            add(call, shown if len(shown) <= ANSWER_MAX else as_shown({"host":words}))
            continue
        call, = answer["content"]
        consent()
        if search and call["name"] == "public_web_search":
            value = search()
        else:
            try:
                value = brain_tool(core, call["input"], rpc, steps, proposal)
            except Proposal as change:
                if not proposal:
                    raise
                return proposal(change.args[0])
            except TryAgain as error:
                value = {"error":error.args[1], "reason":error.args[0]}
        activity({"steps":steps[-8:]})
        content = as_shown(value)
        if len(content) > ANSWER_MAX:
            if proposal or call["name"] == "public_web_search":
                content = content[:ANSWER_MAX] + ("… [truncated at 16000 characters: request fewer fields; get_node reads a long record piece by piece,"
                                                  " with max_bytes under 16000, then body_from at the body_next it gives, with that one field in fields]")
            else:       # only a list of tools is left: rpc answers for the length of the rest
                value = {"error":too_long("tools/list", len(content)) + " Use a longer query.", "reason":"answer_long"}
                content = as_shown(value)
        if not proposal and isinstance(value, dict) and "error" in value:
            mistakes += 1
            reason = value.get("reason")        # a tool's own answer may hold any text here: only a code of ours is logged
            logging.warning("MCP task goes on: %s", reason if reason in KNOWN else "refused")
            if mistakes > MISTAKES_MAX:
                raise ListenerRefused("too_many_mistakes")
        add(call, content)
