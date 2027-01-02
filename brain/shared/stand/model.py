"""A model that says what a test told it to, in the form of /v1/model."""

import json


class Refused(Exception):
    """The model gave no answer, for this reason of the contract."""


class StandInModel:
    """turns: one after another: {"says": text}, {"calls": Tool, "inputs": {…}, "thinks"?: text}, {"declines": True}, or {"refuses": reason}."""

    def __init__(self, turns, cents=0.1):
        self.turns, self.micro_usd, self.asked = list(turns), int(cents * 10_000), []

    def ask_model(self, messages, tools):
        self.asked.append(json.loads(json.dumps({"messages": messages, "tools": tools})))       # as it was then: the talk goes on
        if not self.turns: raise AssertionError("the model was asked once more than the test has turns: %s" % str(messages[-1])[:300])
        turn = self.turns.pop(0)
        if "refuses" in turn: raise Refused(turn["refuses"])
        return answer(turn, self.micro_usd)


def answer(turn, micro_usd=1000):
    """A turn in the form of /v1/model."""
    if turn.get("declines"): content, stop = [{"type": "text", "text": ""}], "refusal"
    elif "says" in turn: content, stop = [{"type": "text", "text": turn["says"]}], "end_turn"
    else:
        call = {"method": "tools/call", "name": turn["calls"], "arguments": turn["inputs"]}
        thought = [{"type": "thinking", "thinking": "", "signature": turn["thinks"]}] if "thinks" in turn else []
        content, stop = [*thought, {"type": "tool_use", "id": "call_1", "name": "brain_mcp", "input": call}], "tool_use"
    return {"content": content, "usage": {"model": "a-stand-in", "input_tokens": 10, "output_tokens": 2, "micro_usd": micro_usd}, "stop_reason": stop}

