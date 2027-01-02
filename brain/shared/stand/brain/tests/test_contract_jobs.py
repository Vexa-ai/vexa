"""The stand-in Brain keeps the contract jobs: it gives and refuses a job as the examples say."""

import unittest

from shared.contracts import examples
from shared.stand.brain import StandInBrain
from shared.stand.brain.jobs import Job
from shared.stand.people import id_of

PAGE = id_of("Page job")
HAS_IT, OVER, SEEN = ("%08d-0000-4000-8000-%012d" % (number, number) for number in (8, 9, 12))      # of the examples: another agent has it; it is over; somebody sees it outside its Group


def ask(asks):
    brain = StandInBrain()
    jobs = brain.jobs.jobs
    for node in (HAS_IT, OVER, SEEN): jobs[node] = Job({**jobs[PAGE].said, "node": node})
    for node in (PAGE, HAS_IT, OVER, SEEN): brain.press(node)
    brain.jobs.take(brain.keys[brain.key("agent")], HAS_IT)
    jobs[OVER].ended, jobs[SEEN].seen_outside = "done", True
    # A list is asked by a program that may only look, a job is taken by one that may change something.
    person = {"program": "Carl's program" if asks["method"] == "POST" else "Anna's program", "job": "Anna"}.get(asks["who"])
    key = None if asks["who"] == "nobody" else brain.key(asks["who"], person)
    reply = brain.ask(asks["method"], asks["path"], asks.get("body"), key)
    return {"status": reply.status, "body": reply.body}


class Contract(unittest.TestCase):
    def test_contract_jobs(self): examples.run("jobs", "double", ask, "exchange")


if __name__ == "__main__": unittest.main()
