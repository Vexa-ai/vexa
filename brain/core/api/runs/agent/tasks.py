"""Tasks: a package describes the assignment, the person signs it, and the agent carries it out as that person."""
import hmac
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from core.api.runs.agent.assignment import Assignment
from core.api.runs.agent.core_door import CoreDoor, body
from core.api.runs.agent.model_door import ListenerRefused, signed
from core.api.runs.agent.model_loop import model_loop


class CloudTask(CoreDoor):
    """A package describes the assignment. Only a browser-signed revision can start it."""

    def dispatch(self, job, action):
        b, policy = body(job), body(action)
        rev = job["rev"] - 1
        if (not action.get("vouched") or action.get("ended") or action["by"] != self.core.seedkeys.OPERATOR
                or job["by"] != self.person or job.get("ended") or b.get("kind") != policy["queue"]
                or b.get("stage") != "waiting" or b.get("executor") != "cloud_mcp"
                or b.get("request") != f"mcp-full-v2-{rev}"):
            return None
        try:
            raw, proof = b["submission"].split(".")
            raw = int(raw)
            proof.encode("ascii")   # a proof is hex: compare_digest refuses any other text
            args = dict(job=job["id"], rev=rev, request=b["request"], dispatch=b["dispatch"])
        except (AttributeError, KeyError, ValueError):
            return None
        tools = self.core.mcp.declared(self.person)
        sender = tools["dispatch_mcp_task"][0]
        if not sender.get("vouched") or not hmac.compare_digest(
                self.core.session_submission(self.person, sender["id"], args, raw), proof):
            return None
        binding = json.loads(b["dispatch"])
        if (binding.get("scope") != "caller-mcp-v2" or binding.get("creator") != policy["creator"]
                or binding["about"] != b["about"]):
            return None
        creator = tools[policy["creator"]][0]
        key = self.core.toolsession.input_key_text(creator["id"], {"args":[b["about"]]})
        if not creator.get("vouched") or self.core.seedkeys.key_id(self.person, key) != job["id"]:
            return None
        return binding, raw

    def update(self, job, action):
        parsed = self.dispatch(job, action)
        if not parsed:
            return
        binding, created = parsed
        jid, policy = job["id"], body(action)
        run = str(uuid.uuid5(uuid.UUID(jid), body(job)["submission"]))
        self.bind(self.core.toolsession.new_session(self.person))
        try:
            def transition(key, **args):
                name = policy[key]
                if not self.core.mcp.declared(self.person)[name][0].get("vouched"):
                    raise ListenerRefused("changed")
                return self.call(name, **args)["rev"]

            rev = transition("claim", record=jid, rev=job["rev"], next="Reading task")
            def beat(line, receipt_rev=None):
                nonlocal rev
                if receipt_rev is None:
                    rev = transition("report", job=jid, rev=rev, said=line[:200])
                elif receipt_rev == rev + 1:
                    rev = receipt_rev
                else:
                    raise ListenerRefused("changed")
            try:
                result = self.execute(binding, jid, run, created, action, beat, lambda: rev)
            except Exception as error:
                logging.warning("MCP task stopped: %s", type(error).__name__)
                reason = {
                    "budget_exceeded":"Model budget reached.",
                    "inference_disabled":"Enable Brain tools and web search in model settings.",
                    "changed":"Model access or the selected record changed.",
                    "visibility":"The destination may have a wider audience than the sources.",
                    "incomplete":"Task incomplete. Check the last step and the record.",
                }.get(str(error), "Agent stopped. Check task history and model access.")
                transition("fail", record=jid, rev=rev, next=reason)
                return
            transition("finish", record=jid, rev=rev, next=result[:400])
        finally:
            self.bind()

    def execute(self, binding, jid, run, created, action, beat, revision):
        about, connection, model = binding["about"], binding["connection"], binding["model"]
        identity = (self.core.worker, self.person, connection, run, created, model)
        mode = dict(operation="chat_tools", consent_revision=binding["consent_revision"], task=True)
        policy = body(action)
        session = self.core.toolsession.check_session(self.person, self.core.AGENT.session)
        lease = self.core.toolsession.lease_of(self.person, session)
        if not lease or str(lease.get("job")) != jid:
            raise ListenerRefused("changed")

        def check():
            self.core.not_ended(self.person)
            current = self.get(jid)
            profiles = [n for n in self.find("ModelProfile") if n["by"] == self.person]
            chosen = []
            for role in policy["profiles"]:
                chosen = [n for n in profiles if body(n).get("role") == role]
                if chosen:
                    break
            if (not self.core.core_setting("worker_on") or len(chosen) != 1
                    or (body(chosen[0])["connection"], body(chosen[0])["model"]) != (connection, model)
                    or current["rev"] != revision() or body(current)["stage"] != "claimed"
                    or body(current)["about"] != about or current.get("ended")
                    or self.core.toolsession.lease_of(self.person, session) != lease):
                raise ListenerRefused("changed")

        def consent():
            check()
            if signed(*identity, **mode).get("ready") is not True:
                raise ListenerRefused("changed")

        consent()

        assignment = Assignment(self, jid, about, policy, beat)
        cached = None
        def search():
            nonlocal cached
            if not assignment.ready():
                return {"error":"Read the assigned job, subject, instruction and practice first."}
            if cached is None:
                beat("Checking public sources")
                cached = signed(*identity, operation="web_search", max_tokens=1024,
                                messages=[{"role":"user","content":binding["public_name"]}])["content"]
            return cached

        result = model_loop(self.core, identity, mode, binding["prompt"], check, consent, assignment.rpc,
                            lambda _: None, lambda _: None, [], search=search)
        check()
        block, = result["content"]
        if not assignment.ready() or not assignment.received or result.get("stop_reason") != "end_turn" or not block["text"].strip():
            raise ListenerRefused("incomplete")
        return assignment.summary


def task_pool(core, people):
    """One bounded pool for the API process. The job revision arbitrates across replicas."""
    def drain(person):
        agent = CloudTask(core, person)
        agent.bind()
        try:
            if core.core_setting("worker_on"):
                for action in agent.find("McpAction"):
                    if not action.get("vouched") or action["by"] != core.seedkeys.OPERATOR:
                        continue
                    for job in agent.find(body(action)["queue"], stage="waiting", executor="cloud_mcp"):
                        try:
                            agent.update(job, action)
                        except Exception:
                            logging.warning("Cloud task unavailable")
        finally:
            core.take_thread_state(None)

    with ThreadPoolExecutor(thread_name_prefix="mcp-task") as pool:
        active = {}
        while True:
            for person in people:
                previous = active.get(person)
                if previous is None or previous.done():
                    if previous and previous.exception():
                        logging.warning("Task queue unavailable")
                    active[person] = pool.submit(drain, person)
            time.sleep(5)
