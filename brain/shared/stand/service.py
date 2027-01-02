"""An outside service, and the Broker before it. Both are none: they keep all in memory and hold no key. The form is that of shared/contracts/broker."""

import io
import json
import re
import urllib.error

from shared.contracts import examples
from shared.stand.model import Refused


BY_HAND = re.compile(r"/api/(own|broker-grants)/|/api/connections/[^/]+/grant$")        # the addresses of `by_hand` in the contract


class StandInService:
    """answers: {the name of a call: its answer, or an Exception}. A call it does not know stops the test."""

    def __init__(self, answers): self.answers, self.asked, self.away = answers, [], False

    def ask(self, call, inputs):
        self.asked.append({"call": call, "inputs": inputs})
        if self.away: raise OSError("nobody answers")
        if call not in self.answers: raise AssertionError("the service was asked for %s, and the test says no answer" % call)
        if isinstance(self.answers[call], Exception): raise self.answers[call]
        return self.answers[call]


class StandInBroker:
    """The form of `broker` in core/api/request/outside.py. services: {the name of a Connection: StandInService}. model: a stand-in of model.py.
    says: {the start of a path: (status, answer), or what makes that of the question}: what a test answers itself. Where the contract has the form `by_hand`, question and answer are held against it. By no other path than these and the two of the contract anybody answers."""

    def __init__(self, services=None, model=None):
        self.services, self.model, self.says = services or {}, model, {}
        self.asked: list[tuple[str, dict]] = []     # the path and the question, None for one without
        self.spent: dict[str, int] = {}             # job -> millionths of a dollar
        self.given: dict[str, dict] = {}            # the number of a question -> its answer: it never goes out twice
        self.full_until = None                      # when what the Brain spends in a day is spent: until then, in seconds since 1970
        self.turns: set = set()                     # of the questions to a model, _which_turn: such an answer is not kept, and not paid twice

    def open(self, request, timeout):
        """A no is raised, as urllib raises it."""
        path, said = request.selector, json.loads(request.data) if request.data else None
        self.asked.append((path, said))
        answers = {"/request": self._request, "/own": self._own, **self.says}
        start = max((start for start in answers if path.startswith(start)), key=len, default=None)
        if start is None: raise OSError("nobody answers")
        status, answer = answers[start](said) if callable(answers[start]) else answers[start]
        if BY_HAND.match(path):
            wrong = examples.fits("broker", "by_hand.schema.json#/$defs/by_hand", {"asks": {"path": path, "body": said}, "answers": {"status": status, "body": answer}})
            if wrong: raise examples.NotInContract("the contract broker has no such question, or no such answer to it, at %s: %s" % (path, wrong))
        body = io.BytesIO(json.dumps(answer).encode() + b"\n")
        if status >= 300: raise urllib.error.HTTPError(request.full_url, status, "no", {}, body)
        body.status, body.headers = status, {}
        return body

    def paths(self): return [path for path, _ in self.asked]

    def _request(self, said):
        if examples.fits("broker", "broker.schema.json#/$defs/request", said): return 400, {"detail": "not of the form"}
        number = said["request_id"]
        if number not in self.given:
            answer = {"v": 1, "request_id": number, **self._of_service(said)}
            if answer["status"] == "failed": return 200, answer             # not kept: the same number is tried again
            self.given[number] = answer
        return 200, self.given[number]

    def _of_service(self, said):
        service = self.services.get(said["connection"])
        if service is None: return {"status": "refused", "reason": "undeclared connection"}
        try: return {"status": "ok", "answer": service.ask(said["call"], said["args"])}
        except Exception as error: return {"status": "failed", "reason": type(error).__name__}

    def _own(self, said):
        """A question to a model, with the key of the person. An answer that grows comes as its last line alone."""
        if examples.fits("broker", "inference.schema.json#/$defs/request", said): return 400, {"detail": "not of the form"}
        if self.model is None: return 404, {"status": "refused", "reason": "not_found"}
        inputs = said["args"]
        if said["call"] == "spent":
            all_ = sum(self.spent.values())
            return 200, {"status": "ok", "answer": {"provider": "A stand-in", "today": all_, "month": all_, "full_until": self.full_until}}
        if "for_all" in said and self.full_until: return 409, {"status": "refused", "reason": "full_today"}
        if "messages" not in inputs: return 200, {"status": "ok", "answer": {"ready": True, "model": inputs["model"]["name"]}}
        tools = {"chat_tools": ["brain_mcp"] + ["public_web_search"] * bool(inputs.get("task")), "web_search": ["public_web_search"]}.get(said["call"], [])
        turn = _which_turn(said)
        if turn in self.turns: return 409, {"status": "refused", "reason": "duplicate_request"}
        self.turns.add(turn)
        try: answer = self.model.ask_model(inputs["messages"], tools)
        except Refused as no: return 409, {"status": "refused", "reason": str(no)}
        self.spent[inputs["job"]] = self.spent.get(inputs["job"], 0) + answer["usage"]["micro_usd"]
        return 200, {"status": "ok", "answer": answer}


def _which_turn(said):
    """By what the Broker knows a question to a model again. One in texts alone, and one that the Brain pays for, goes by its number; else a job has one search or one first turn, and one
    of each later round. A task counts its turns apart from its search."""
    inputs = said["args"]
    if said["call"] == "messages" or "for_all" in said: return said["nonce"]
    return inputs["job"], inputs["round"] if inputs.get("task") or inputs.get("round") else None
