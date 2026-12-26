"""The agent's side of agent-jobs.v1 (shared/contracts/agent-jobs.v1), held to the contract's own examples: it takes each accepted
job, leaves each refused one, and every call it makes fits the schema. The core is a stand-in that makes ids and submissions as
the contract's README says. No database, no broker, no model."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import hashlib
import hmac
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from core.api.runs.agent.chat import Dialogue
from core.api.runs.agent.live_notes import Listener
from core.api.runs.agent.model_door import ListenerRefused, ResearchError
from core.api.runs.agent_answers import selection
from core.api.runs.agent.research import Research
from core.api.runs.agent.start import SESSION_TOOLS
from core.api.runs.agent.tasks import CloudTask
from core.tests.api.runs.agent.contract_examples import Contract

CONTRACT = Contract("agent-jobs.v1")
INFERENCE = Contract("inference.v1")
NAMESPACE = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"
JOBS = {e["title"]: e for e in CONTRACT.named("job")}
MADE = JOBS["a package's task sent to the agent"]["with"]
PROFILE = CONTRACT.named("profile")[0]["value"]
ACTION = CONTRACT.named("action")[0]["value"]
POLICY = ACTION["body"]
MODEL = PROFILE["body"]["model"]
STEPS = {POLICY[field]: field for field in ("claim", "report", "finish", "fail")}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def derived(*parts):
    raw = bytearray(hashlib.sha256(":".join((NAMESPACE, *parts)).encode()).digest()[:16])
    raw[6], raw[8] = raw[6] & 15 | 128, raw[8] & 63 | 128
    return str(uuid.UUID(bytes=bytes(raw)))


def submission(person, tool, args, at):
    text = b"session-submission-v1\0" + canonical([person, tool, args, at]).encode()
    return hmac.new(MADE["key"].encode(), text, hashlib.sha256).hexdigest()


class Core:
    """Stands in for the API module: answers reads from the examples and keeps every other call the agent makes."""
    Fail = PermissionError

    def __init__(self, job):
        self.job, self.calls, self.rev, self.stale = job, [], job["rev"], []
        tools = {name: ({"id": MADE["tool"], "vouched": True},) for name in (*SESSION_TOOLS, *STEPS)}
        tools[POLICY["creator"]] = ({"id": MADE["creator"], "vouched": True},)
        self.mcp = SimpleNamespace(call_tool=self.call_tool, declared=lambda person: tools)
        self.mcpauth = SimpleNamespace(AGENT="agent")
        self.AGENT = SimpleNamespace(v=None, session=None)
        self.worker = object()
        self.session_submission = submission
        self.seedkeys = SimpleNamespace(
            OPERATOR=MADE["operator"], key_id=derived, sid=lambda key: derived(MADE["operator"], key),
            space_key_id=lambda space, key: derived("space", space, key))
        self.toolsession = SimpleNamespace(
            new_session=lambda person: "session",
            input_key_text=lambda tool, read: "tool:%s:%s" % (tool, hashlib.sha256(canonical(read).encode()).hexdigest()))
        self.connections = SimpleNamespace(door_settings=lambda: {"on": True}, node_owner=lambda person, node, on: (person,))

    def not_ended(self, person): pass
    def take_thread_state(self, state): pass
    def core_setting(self, name): return True

    def call_tool(self, person, name, args, session=None):
        if name == "find":
            return {"results": [{"id": PROFILE["id"]}] if args["kind"] == "ModelProfile" else []}
        if name == "get_node":
            return {"node": self.node(args["id"])}
        self.calls.append((name, args))
        if name == "read_transcript":
            return CONTRACT.named("transcript_page")[0]["value"]
        if name == "reply_chat":                 # writes the reply, a record of its own
            return {"tool": MADE["tool"], "results": [{"id": args["thread"], "rev": 1}]}
        if args["rev"] != self.rev:
            self.stale.append(name)
        self.rev += 1
        return {"tool": MADE["tool"], "results": [{"id": self.job["id"], "rev": self.rev}]}

    def node(self, node):
        if node == PROFILE["id"]:
            return PROFILE
        kinds = {self.job["body"].get("thread"): {"kind": "ChatThread"}}
        return {"id": node, "by": self.job["by"], "rev": 1, "can_change": True,
                "body": kinds.get(node, {"kind": "Meeting", "status": "active"})}


class Inline:
    """A thread that runs when it is started."""
    def __init__(self, target, args, daemon): self.target, self.args = target, args
    def start(self): self.target(*self.args)
    def is_alive(self): return False


def answers(kind):
    found = {e["title"]: e["value"] for e in INFERENCE.named("response")}
    return found[kind]["body"]["answer"]


def broker(*identity, operation="messages", messages=None, **more):
    if messages is None:
        return answers("ready")
    return answers("findings with their sources" if operation == "web_search" else "text with its cost")


class AgentJobsContractTest(unittest.TestCase):
    def fits(self, part, value):
        self.assertEqual(CONTRACT.errors(part, value), [], value)

    def run_job(self, job, model=broker, turn=None):
        """offer the job to everything that takes jobs; -> the names of the calls made, each of which fits the contract"""
        core = Core(job)
        listener = Listener(core, job["by"])
        def once(seconds):                      # one page of the transcript, then the meeting ends
            core.node = lambda node: {"body": {"status": "ended"}}
        def execute(agent, binding, jid, run, created, action, beat, revision):
            self.fits("dispatch", binding)
            beat("Checking public sources")
            return (turn or (lambda: "No change: the page is current."))()
        takers = (lambda: listener.start_job(job, selection([PROFILE], job["by"], "meetings")),
                  lambda: Research(core, job["by"]).update(job), lambda: Dialogue(core, job["by"]).answer(job),
                  lambda: CloudTask(core, job["by"]).update(job, ACTION))
        with patch("core.api.runs.agent.live_notes.signed", model), patch("core.api.runs.agent.research.signed", model), patch("core.api.runs.agent.chat.signed", model), \
                patch("core.api.runs.agent.live_notes.threading.Thread", Inline), patch("core.api.runs.agent.live_notes.time.sleep", once), \
                patch.object(CloudTask, "execute", execute), patch.object(Dialogue, "brain_turn", turn or self.brain_turn):
            for take in takers:
                try:
                    take()
                except (KeyError, ValueError):   # the agent's own loops log a job they cannot read, and go on
                    pass
        self.assertEqual(core.stale, [])         # each change names the revision the change before it answered
        for name, args in core.calls:
            if name in STEPS:
                self.fits("task_call", {"field": STEPS[name], "arguments": args})
            else:
                self.fits("call", {"name": name, "arguments": args})
            if name == "chat_activity":
                self.fits("activity", json.loads(args["activity"]))
        return [name for name, _ in core.calls]

    @staticmethod
    def brain_turn(agent, job, progress, activity):
        progress("We agreed")
        activity({"steps": ["Read · get_node"]})
        return answers("text with its cost")

    def test_each_job_is_taken_and_finished(self):
        self.assertEqual({t: self.run_job(e["value"]) for t, e in JOBS.items()}, {
            "a live notes job": ["claim_agent_job", "read_transcript", "job_beat", "job_beat", "finish_agent_job"],
            "a web update a person asked for": ["claim_agent_job", "job_beat", "save_web_update", "finish_agent_job"],
            "a plain chat request": ["claim_chat_request", "reply_chat", "finish_chat_request"],
            "a chat request that may read the brain":
                ["claim_chat_request", "chat_progress", "chat_activity", "reply_chat", "finish_chat_request"],
            "a package's task sent to the agent": ["claim_task", "report_task", "finish_task"]})

    def test_a_job_that_stops_is_failed(self):
        def model(*identity, operation="messages", messages=None, **more):
            if messages is None:
                return answers("ready")
            raise (ResearchError if operation == "web_search" else ListenerRefused)("budget_exceeded")
        def turn(*args):
            raise ListenerRefused("budget_exceeded")
        for title, example in JOBS.items():
            with self.subTest(title):
                self.assertTrue(self.run_job(example["value"], model, turn)[-1].startswith("fail_"))

    def test_each_refused_job_is_left_alone(self):
        for example in CONTRACT.named("job", "refuse"):
            with self.subTest(example["title"]):
                self.assertEqual(self.run_job(example["value"]), [])

    def test_a_job_another_person_wrote_is_left_alone(self):
        for title, example in JOBS.items():
            if title != "a live notes job":
                with self.subTest(title):
                    core = Core(example["value"])
                    for take in (Research(core, MADE["creator"]).update, Dialogue(core, MADE["creator"]).answer,
                                 lambda job, core=core: CloudTask(core, MADE["creator"]).update(job, ACTION)):
                        take(example["value"])
                    self.assertEqual(core.calls, [])

    def test_a_proposed_change(self):
        job = JOBS["a chat request that may read the brain"]["value"]
        change = json.loads(json.dumps(CONTRACT.named("activity")[1]["value"]["proposal"]))
        core = Core(job)
        said = []
        def loop(core, identity, params, prompt, check, consent, rpc, progress, activity, steps, proposal):
            return proposal(change)
        core.toolsession.open_in_session = lambda *a: None
        with patch("core.api.runs.agent.chat.signed", broker), patch("core.api.runs.agent.chat.model_loop", loop):
            Dialogue(core, job["by"]).brain_turn(job, None, said.append)
        self.fits("activity", said[0])
        args = [job["body"]["thread"], job["body"]["binding"], change]
        self.assertEqual(said, [{"steps": [], "proposal": change, "proof": submission(job["by"], "proposal:" + job["id"], args, 0)}])

    def test_what_a_job_carries(self):
        chat = JOBS["a chat request that may read the brain"]["value"]["body"]
        self.fits("chat_binding", json.loads(chat["binding"]))
        self.fits("dispatch", json.loads(JOBS["a package's task sent to the agent"]["value"]["body"]["dispatch"]))

    def test_actions_and_profiles(self):
        task = JOBS["a package's task sent to the agent"]["value"]
        agent = CloudTask(Core(task), task["by"])
        self.assertTrue(agent.dispatch(task, ACTION))
        for example in CONTRACT.named("action", "refuse"):
            self.assertIsNone(agent.dispatch(task, example["value"]))
        self.assertEqual(selection([PROFILE], PROFILE["by"], "chat"), (PROFILE["body"]["connection"], MODEL))
        for example in CONTRACT.named("profile", "refuse"):
            self.assertIsNone(selection([example["value"]], PROFILE["by"], "chat"))

    def test_the_tools_that_ask_for_a_job(self):
        self.assertEqual(sorted(SESSION_TOOLS), CONTRACT.schema["$defs"]["attest"]["properties"]["name"]["enum"])


if __name__ == "__main__":
    unittest.main()
