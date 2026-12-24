"""The turns of an agent: ask the model, run the tool it asks for, tell it what came back, until it is done.

It is given both the model and the tools as functions, so the same loop serves every agent and runs over stand-ins.
"""

import json

RESULT_CHARS = 16000   # the longest answer of a tool that goes back to the model
MICRO_USD = 10_000     # in one US cent


def turns(ask, use, prompt, most, cents):
    """At most `most` turns and `cents` of cost. ask(messages, round, left) is one metered call of the model, left the millionths of a
    dollar it may still cost; use(input) runs the tool call it asked for. -> {why, text, turns, micro_usd}; why is the model's own word for
    its end, or turns or budget when one of them is used up"""
    messages, spent, top = [{"role": "user", "content": prompt}], 0, cents * MICRO_USD
    for n in range(most):
        said = ask(messages, n, top - spent)
        spent += said["usage"]["micro_usd"]
        block, = said["content"]
        if said["stop_reason"] != "tool_use": return _ended(said["stop_reason"], block["text"], n + 1, spent)
        if spent >= top: return _ended("budget", "", n + 1, spent)
        messages += [{"role": "assistant", "content": [block]},
                     {"role": "user", "content": [{"type": "tool_result", "tool_use_id": block["id"], "content": _short(use(block["input"]))}]}]
    return _ended("turns", "", most, spent)


def _ended(why, text, n, spent): return {"why": why, "text": text, "turns": n, "micro_usd": spent}


def _short(value):
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= RESULT_CHARS else text[:RESULT_CHARS] + "… [cut: ask for less]"
