"""The sending. The Brain is asked at one address, and answers three questions: what is in force, what would change, and put it in."""
import json
import time
from dataclasses import dataclass, field, fields

from installer import Refused
from installer.send.bundle import writes
from installer.to_nodes.check import of_contract

INSTALL = "/v1/install"
REQUEST_BYTES = next(one["largest"] for one in of_contract("api/addresses.json")["addresses"] if one["path"] == INSTALL)
AGAIN = (2, 5, 10)                                          # seconds before it is asked again when it is busy or gave no answer
WAITS = 300 + 30                                            # seconds for one question: longer than an install may take in any Brain, as in core/sql/nodes/settings.sql#install_seconds.most
BESIDE = 2                                                  # seconds before it is asked whether somebody else's install is done
A_YES, LOOKS_AGAIN = 900, 3                                 # seconds a person has to say yes here, and between two looks whether they did


@dataclass(frozen=True)
class Answer:
    """The parts are those of the contract. One that did not come is empty"""
    seen: str | None = None
    by: str | None = None
    says: list | tuple = ()
    changes: list | tuple = ()
    contents: list | tuple = ()
    access: list | tuple = ()
    in_the_way: list | tuple = ()
    fit: list | tuple = ()
    later: list | tuple = ()
    takes_away: list | tuple = ()
    turns: list | tuple = ()
    goes: list | tuple = ()
    left: list | tuple = ()
    do_not_run: list | tuple = ()
    used_below: list | tuple = ()
    waits: str | None = None                                # what waits for a person's yes, and the address where they give it
    confirm: str | None = None
    in_force: dict = field(default_factory=dict)
    more: dict = field(default_factory=dict)                # parts this installer does not know: shown as they came


KNOWN = {one.name for one in fields(Answer)} - {"more"}


def answer_of(body):
    return Answer(**{name: said for name, said in body.items() if name in KNOWN}, more={name: said for name, said in body.items() if name not in KNOWN})


def send(asked, brain, key, seconds=WAITS):
    """`asked`: a request (bundle.py). `key`: a key, or a function that gives one. A write that got no answer is sent again as it is: under the
    same number the Brain does it once, and answers it again"""
    if len(json.dumps(asked).encode()) > REQUEST_BYTES: raise Refused("too_big", "these Packages are more than one request carries. Put them in a few at a time, those first that others stand on")
    until, pauses, lost = time.monotonic() + seconds, list(AGAIN), False
    while True:
        try: reply, wrong = brain.ask("POST", INSTALL, asked, key=key() if callable(key) else key, seconds=max(1, until - time.monotonic())), None
        except Refused as no: reply, wrong = None, no
        if reply and reply.status in (200, 202): return answer_of(reply.body)
        if reply and reply.status < 500: raise refused(reply)              # a plain no is one also to a write that was sent before
        wrong = wrong or refused(reply)
        lost = lost or writes(asked) and wrong.reason == "no_answer"
        if wrong.reason == "another_runs": pause = BESIDE
        else: pause = pauses.pop(0) if pauses and wrong.reason in ("busy", "away", "no_answer") else None
        if pause is None or time.monotonic() + pause >= until: raise not_known(wrong) if lost else wrong
        time.sleep(pause)


def refused(reply):
    """the Brain's own word and sentence. A front of it that answers in its place has no word, and does not know what the Brain did"""
    body = reply.body
    wrong = "; ".join("%s %s" % (one.get("where", ""), one.get("why", "")) for one in body.get("wrong") or () if isinstance(one, dict))
    why = "%s%s" % (body.get("error") or "the Brain answered %d" % reply.status, ": " + wrong if wrong else "")
    return Refused(body.get("reason") or "no_answer", why, body.get("name"), answer_of(body["answer"]) if isinstance(body.get("answer"), dict) else None)


def not_known(wrong): return Refused("no_answer", "%s. Nobody knows whether it was written: look at the same Packages, and see whether anything is left to do" % wrong.why)


def wait_for_yes(asked, answer, brain, key, seconds=A_YES):
    """The same request says how it stands. Whoever stops waiting loses nothing: what waits is kept by the Brain"""
    until = time.monotonic() + seconds
    while answer.confirm and time.monotonic() < until:
        time.sleep(LOOKS_AGAIN)
        answer = send(asked, brain, key)
    return answer


def in_force(names, brain, key, group="all"):
    """{name: its version, its files ..}, of these and all they stand on. One that was never there is left out"""
    return send({"in_force": sorted(names), "group": group}, brain, key).in_force if names else {}
