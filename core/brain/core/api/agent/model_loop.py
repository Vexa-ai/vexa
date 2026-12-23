"""The model's turns over the brain's own tools: ask the model, run the one tool it names, give the result back."""
import json

from agent.model_door import ListenerRefused, signed


class Proposal(Exception):
    """A change the model asked for. It is shown to the person, not made."""


def public_result(value):
    """Exclude operational fields from records, including serialized JSON bodies."""
    if isinstance(value, dict):
        return {k:public_result(v) for k,v in value.items() if not any(
            term in k.lower() for term in ("secret","password","token","submission","credential","authorization","proof",
                                          "api_key","apikey","cookie","binding","dispatch","_meta","inbox"))}
    if isinstance(value, list):
        return [public_result(item) for item in value]
    if isinstance(value, str) and value.lstrip().startswith(("{","[")):
        try:
            return public_result(json.loads(value))
        except ValueError:
            pass
    return value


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
                raise ListenerRefused("incomplete")
            if name in offered and (not proposal or not {"request_id", "dry_run", "submission"}.intersection(args)):
                value = rpc(name, args)
                steps.append(("Read · " if proposal else "MCP · ") + name)
        except core.Fail as error:
            if not proposal:
                raise ListenerRefused("incomplete") from error
            steps.append("Unavailable")
    return value


def model_loop(core, identity, params, prompt, check, consent, rpc, progress, activity, steps,
               *, proposal=None, search=None):
    """Both entry points run the same model turn, MCP discovery and resolved tool calls."""
    messages = [{"role": "user", "content": prompt}]
    while True:
        check()
        answer = signed(*identity, messages=messages, max_tokens=1024, round=len(messages)//2,
                        progress=progress, **params)
        if answer.get("stop_reason") != "tool_use":
            return answer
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
        activity({"steps":steps[-8:]})
        content = json.dumps(public_result(value), ensure_ascii=False, default=str)
        if len(content) > 16000:
            if not proposal:
                raise ListenerRefused("incomplete")
            content = content[:16000] + "… [truncated, request fewer fields]"
        messages.extend([{"role":"assistant", "content":[call]}, {"role":"user","content":[
            {"type":"tool_result","tool_use_id":call["id"],"content":content}]}])
