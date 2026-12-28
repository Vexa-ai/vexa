"""Tasks: a package describes the assignment, the person signs it, and the agent carries it out as that person."""
import hmac
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from core.api.agent.assignment import Assignment
from core.api.agent.answers import body
from core.api.agent.core_door import CoreDoor
from core.api.agent.model_door import CHAT_FAILURES, AgentRefused, ResearchError, signed
from core.api.agent.model_loop import model_loop
from core.api.agent.written import Look

# Why a task stopped: the code goes to the log, the words to the person. What a chat says too is in CHAT_FAILURES.
STOPPED = {
    **CHAT_FAILURES,
    "inference_disabled": "Enable Brain tools and web search in model settings.",
    "changed": "Model access or the selected record changed. Check both, then send this again.",
    "visibility": "The destination may have a wider audience than the sources.",
    "no_receipt": "The model ended before the task was done, twice more after it was asked to go on. Check the record, then send this again.",
    "change_refused": "The changes the model tried were not made, and nothing was saved. Check the record, then send this again.",
    "answer_cut": "The model's answers were too long and were cut off. Check the record, then send this again.",
    "context_unread": "The model ended before it read the task, the record and its rules. Nothing was changed. Send this again.",
    "context_long": "The record, the instruction or the rules are too long for the model to read. Shorten them, then send this again.",
    "rules_cut": "One of the rules in use is too long to read whole. Shorten it, then send this again.",
    "too_many_mistakes": "Too many steps of this task came to nothing. Check the record, then send this again.",
    "too_many_turns": "The task took more steps than one task may. Send a smaller task.",
    **{code: "A change was made, but reading it back did not show it. Check the record before you send this again." for code in (
        "unseen_change", "unseen_record", "unseen_fact", "unseen_link", "unseen_end", "unseen_name", "unseen_kind")},
    "receipt_unseen": "The task did its work, but its receipt was not found afterwards. Check the record before you send this again.",
    "old_job": "Permission changed after this was sent. Send this again.",
    "usage_limit": "Too many steps for one task or one month. Send a smaller task.",
    "bad_messages": "Too long for one task. Send a smaller task.",
    "duplicate_request": "This step was already sent. Send this again.",
    "bad_model_response": "The answer was cut off or not understood. Check the record, then send this again. If it repeats, report it.",
    "unavailable": "No answer for now. Check the record, then send this again in a few minutes.",
    "no_answer": "No answer for now. Check the record, then send this again in a few minutes.",
    "core_unavailable": "No answer for now. Check the record, then send this again in a few minutes.",
    "usage_busy": "Busy for now. Check the record, then send this again in a few minutes.",
    "too_many": "Too many calls at once. Check the record, then send this again in a few minutes.",
    "lost_race": "The record changed meanwhile. Check it, then send this again.",
    "unknown": "Stopped by a fault in the Brain. Check the record, then send this again. If it repeats, report it.",
}


def stop_code(error):
    """One of the codes above. Nothing else of the error is passed on: its text may hold someone's data."""
    if isinstance(error, (AgentRefused, ResearchError)):
        code = error.args[0] if error.args else None
        return code if isinstance(code, str) and code in STOPPED else "unknown"
    if getattr(error, "status", None) == 409:
        return "lost_race"
    return "unavailable" if isinstance(error, OSError) else "unknown"


class CloudTask(CoreDoor):
    """A package describes the assignment. Only a browser-signed revision can start it."""
    micro_usd = 0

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
        try:
            binding = json.loads(b["dispatch"])
            if (binding.get("scope") != "caller-mcp-v2" or binding.get("creator") != policy["creator"]
                    or binding["about"] != b["about"]):
                return None
        except (AttributeError, KeyError, TypeError, ValueError):
            return None                      # a dispatch that does not read is no task: it never stops the others
        creator = tools[policy["creator"]][0]
        key = self.core.toolsession.input_key_text(creator["id"], {"args":[b["about"]]})
        if not creator.get("vouched") or self.core.seedkeys.key_id(self.person, key) != job["id"]:
            return None
        return binding, raw

    def update(self, job, action):
        """runs one waiting job -> False when it fails its check and stays as it is, so that it holds no look open"""
        try: parsed = self.dispatch(job, action)
        except KeyError: parsed = None   # its tool is no longer declared
        if not parsed:
            return False
        binding, created = parsed
        jid, policy = job["id"], body(action)
        run = str(uuid.uuid5(uuid.UUID(jid), body(job)["submission"]))
        self.bind(self.core.toolsession.new_session(self.person))
        try:
            def transition(key, **args):
                name = policy[key]
                if not self.core.mcp.declared(self.person)[name][0].get("vouched"):
                    raise AgentRefused("changed")
                return self.call(name, **args)["rev"]

            self.micro_usd = 0
            rev = transition("claim", record=jid, rev=job["rev"], next="Reading task")
            def beat(line, receipt_rev=None):
                nonlocal rev
                if receipt_rev is None:
                    rev = transition("report", job=jid, rev=rev, said=line[:200])
                elif receipt_rev == rev + 1:
                    rev = receipt_rev
                else:
                    raise AgentRefused("changed")
            try:
                result = self.execute(binding, jid, run, created, action, beat, lambda: rev)
            except Exception as error:
                code = stop_code(error)
                logging.warning("MCP task stopped: %s %s", type(error).__name__, code)
                transition("fail", record=jid, rev=rev, next=f"{STOPPED[code]} ({', '.join([code] + self.cost())})")
                return
            transition("finish", record=jid, rev=rev, next=' '.join([result[:380]] + [f"({c})" for c in self.cost()]))
        finally:
            self.bind()

    def spent(self, usage):
        self.micro_usd += (usage or {}).get("micro_usd", 0)

    def cost(self):
        """What the model cost in this run, as the broker counted it; empty when it named no cost."""
        return [f"${self.micro_usd / 1e6:.4f}"] if self.micro_usd else []

    def execute(self, binding, jid, run, created, action, beat, revision):
        about, connection, model = binding["about"], binding["connection"], binding["model"]
        identity = (self.core.worker, self.person, connection, run, created, model)
        mode = dict(operation="chat_tools", consent_revision=binding["consent_revision"], task=True)
        policy = body(action)
        session = self.core.toolsession.check_session(self.person, self.core.AGENT.session)
        lease = self.core.toolsession.lease_of(self.person, session)
        if not lease or str(lease.get("job")) != jid:
            raise AgentRefused("changed")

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
                raise AgentRefused("changed")

        def consent():
            check()
            if signed(*identity, **mode).get("ready") is not True:
                raise AgentRefused("changed")

        consent()

        assignment = Assignment(self, jid, about, policy, beat)
        cached = None
        def search():
            nonlocal cached
            if not assignment.ready():
                return {"error":"Read the assigned job, subject, instruction and practice first."}
            if cached is None:
                beat("Checking public sources")
                answer = signed(*identity, operation="web_search", max_tokens=1024,
                                messages=[{"role":"user","content":binding["public_name"]}])
                self.spent(answer.get("usage"))
                cached = answer["content"]
            return cached

        def unfinished(reason):
            if assignment.received:
                return None
            receipt = policy["receipt"]
            if reason == "max_tokens":
                return "answer_cut", "Your reply was cut off. Write no long text: make one tool call at a time.", receipt
            if not assignment.ready():
                return ("context_unread", "The task is not done. Read the assigned job, its subject and the instruction, each with get_node and "
                        f"include body, and the rules with {policy['rules']}, then do what they say.", receipt)
            return ("change_refused" if assignment.failed and not assignment.saved else "no_receipt",
                    f"Your text ends nothing: the task is not done until {receipt} is saved. Do what is left, then call {receipt}. "
                    + assignment.receipt_words(), receipt)

        model_loop(self.core, identity, mode, binding["prompt"], check, consent, assignment.rpc,
                   lambda _: None, lambda _: None, [], search=search, unfinished=unfinished, spent=self.spent)
        check()
        return assignment.summary


def task_pool(core, written):
    """One bounded pool for the API process; written: {person: what was written in their sight}. The job revision arbitrates across replicas."""
    looks = {person: Look(w, "McpAction") for person, w in written.items()}

    def drain(person):
        agent = CloudTask(core, person)
        agent.bind()
        try:
            if core.core_setting("worker_on") and looks[person].due():
                kinds, found = {"McpAction"}, False
                for action in agent.find("McpAction"):
                    if not action.get("vouched") or action["by"] != core.seedkeys.OPERATOR:
                        continue
                    queue = body(action)["queue"]
                    kinds.add(queue)
                    for job in agent.find(queue, stage="waiting", executor="cloud_mcp"):
                        try:
                            found = agent.update(job, action) is not False or found
                        except Exception as error:
                            found = True   # tried again at the next look
                            logging.warning("Cloud task not run here: %s %s", type(error).__name__, stop_code(error))
                if not found:
                    looks[person].done(*kinds)
        finally:
            core.take_thread_state(None)

    with ThreadPoolExecutor(thread_name_prefix="mcp-task") as pool:
        active = {}
        while True:
            for person in written:
                previous = active.get(person)
                if previous is None or previous.done():
                    if previous and previous.exception():
                        logging.warning("Task queue unavailable")
                    active[person] = pool.submit(drain, person)
            time.sleep(5)
