"""The door of the stand-in Brain: who asks, may this key come in here, and who answers.

What a job needs is alive: jobs.py. Any other question is answered by the examples of the contract, and one that has no example stops the test."""

import json
import threading
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

from shared.contracts import examples
from shared.stand import people
from shared.stand.brain.jobs import Jobs, No, Nothing
from shared.stand.clock import StandInClock
from shared.stand.model import Refused

AWAY = (503, {"reason": "busy", "error": "The Brain gave no answer."})
STATUS = {"too_often": 429, "busy": 503}       # of the reasons a model gives; any other is 409


class Reply(NamedTuple):
    status: int
    headers: dict
    body: dict | None


class Asked(NamedTuple):
    method: str
    path: str
    body: dict | None
    who: str


class Key(NamedTuple):
    who: str                    # a word of shared/contracts/api/addresses.json
    account: str | None         # a name of people.py
    session: str | None = None


class StandInBrain:
    """clock: StandInClock; then a wait ends when the test says so. model: a stand-in of model.py, or {the Node of a job: its own}.
    given: what holds for an install beforehand, in the words of shared/contracts/package."""

    def __init__(self, model=None, clock=None, given=None):
        self.model, self.clock, self.given = model, clock or StandInClock(), given or {}
        self.jobs = Jobs(self.clock)
        self.asked: list[Asked] = []
        self.keys: dict[str, Key] = {}
        self.goes_wrong: list[str] = []
        self.changed = threading.Condition(threading.RLock())       # one question after another, and whoever waits hears of each

    # ---- what a part calls, as it would call the real one

    def ask(self, method, path, body=None, key=None, headers=None, seconds=30):
        """The form in which the agent and the installer ask any Brain. What would wait is answered at once with nothing new."""
        with self.changed:
            self._note(method, path, body, key)
            return self._reply(method, path, body, key, may_wait=False)

    def asks(self): return Asks(self)

    # ---- what a test calls

    def key(self, who, account=None):
        """A made-up key that opens what this `who` opens and nothing else."""
        text = "made-up-key-%d" % (len(self.keys) + 1)
        self.keys[text] = Key(who, account)
        return text

    def next(self, what, times=1):
        """The next questions go wrong: "away": no answer, and nothing done; "lost answer": done, and no answer."""
        if what not in ("away", "lost answer"): raise AssertionError("next() knows no %s" % what)
        with self.changed: self.goes_wrong += [what] * times

    def press(self, job):
        """The person asked for it. Without this no job waits."""
        with self.changed:
            self.jobs.press(job)
            self.changed.notify_all()

    def hear(self, node, new):
        """This was said there: whoever waits for it is answered."""
        with self.changed:
            self.jobs.hear(node, new)
            self.changed.notify_all()

    def over(self, node):
        """The meeting has ended."""
        with self.changed:
            self.jobs.over.add(node)
            self.changed.notify_all()

    # ---- inside

    def _note(self, method, path, body, key):
        found = self._key(key)
        self.asked.append(Asked(method, path, body, found.who if found else "nobody"))

    def _key(self, text): return self.keys.get(text) or self.jobs.key(text)

    def _reply(self, method, path, body, key, may_wait):
        """None: it waits, and there is nothing yet."""
        wrong = self.goes_wrong.pop(0) if self.goes_wrong else None
        if wrong == "away": return Reply(AWAY[0], {}, AWAY[1])
        try: status, said = self._answer(method, path, body, self._key(key))
        except No as no: status, said = no.status, {"reason": no.why, "error": "No."}
        except Nothing as nothing:
            if may_wait: return None
            status, said = 200, nothing.said
        self.changed.notify_all()
        if wrong: return Reply(AWAY[0], {}, AWAY[1])
        return Reply(status, {}, json.loads(json.dumps(said)))

    def _answer(self, method, path, body, key):
        address = urlsplit(path)
        if address.path == "/v1/job":
            self._only(key, "agent", "program")
            looks = key.account in people.ONLY_LOOKS             # no job is there for it
            if method == "POST": return 201, self.jobs.take(key, None if looks else body["node"])
            return 200, {"jobs": [], "more": False} if looks else self.jobs.waiting(wait=int(parse_qs(address.query).get("seconds", ["0"])[0]))
        if address.path == "/mcp":
            self._only(key, "job")
            return 200, self.jobs.mcp(key.session, body)
        if address.path == "/v1/model" and self.model is not None:
            self._only(key, "job")
            job = self.jobs.at_work(key.session)
            model = self.model.get(job.node) if isinstance(self.model, dict) else self.model
            if model is None: raise AssertionError("the test has no model for this job")
            wrong = examples.fits("api", "api.schema.json#/$defs/ask_model", body)
            if wrong: raise AssertionError("the model is asked in a form the contract does not have: %s" % wrong)
            try: answer = model.ask_model(body["messages"], body["tools"])
            except Refused as no: raise No(STATUS.get(str(no), 409), str(no)) from no
            job.cost += answer["usage"]["micro_usd"]
            return 200, answer
        if address.path == "/v1/install":
            return self._as_written("package", {"who": key.who if key else "nobody", "given": self.given, "request": body})
        asks = {"who": key.who if key else "nobody", "as": key and key.account, "method": method, "path": path, "body": body}
        return self._as_written("api", {name: value for name, value in asks.items() if value is not None})

    def _as_written(self, contract, asks):
        said = examples.answer(contract, asks)
        return said["status"], said["body"]

    def _only(self, key, *who):
        if key is None: raise No(401, "sign_in")
        if key.who not in who: raise No(403, "not_here")


class Asks:
    """Many questions that wait at once. A wait ends when something came, or when the clock of the test says it is over."""

    def __init__(self, brain): self.brain, self.waiting = brain, []

    def put(self, name, method, path, body=None, key=None, seconds=30):
        with self.brain.changed:
            self.brain._note(method, path, body, key)
            self.waiting.append((name, method, path, body, key, self.brain.clock() + min(seconds, 25)))

    def next(self, seconds):
        """The first that is answered; None when none is. It does not wait `seconds`, for the clock of the test does not go by itself, but a moment for the
        other threads."""
        with self.brain.changed:
            for _ in range(2):
                for at, (name, *question, until) in enumerate(self.waiting):
                    reply = self.brain._reply(*question, may_wait=self.brain.clock() < until)
                    if reply is not None:
                        del self.waiting[at]
                        return name, reply
                self.brain.changed.wait(0.01)
        return None
