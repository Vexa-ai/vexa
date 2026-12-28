"""Chat: a reply in a person's own thread, and in Brain mode a turn that reads as them and proposes changes."""
import hmac
import json
import logging
import time

from core.api.agent.answers import body, selection
from core.api.agent.core_door import CoreDoor
from core.api.agent.model_door import CHAT_FAILURES, AgentRefused, signed
from core.api.agent.model_loop import Proposal, model_loop
from core.api.agent.written import Look


class Dialogue(CoreDoor):
    """Reply only to a signed, explicit request for this person's own thread."""
    def __init__(self, core, person):
        super().__init__(core, person)
        # requests valid() refused while the request tools stay as they are: a request's revision only grows, and its
        # proof is checked against those tools, so a refused one becomes valid only when they change
        self.refused, self.refused_under = set(), None

    REFUSED_MAX = 10000   # the refused requests kept apart at most; past it, they are read once more

    def request_tools(self):
        declared = self.core.mcp.declared(self.person)
        return tuple(declared[mode][0]["id"] if mode in declared else None for mode in ("request_chat", "request_brain_chat"))

    def valid(self, job):
        b = body(job)
        if (job["by"] != self.person or job["rev"] != 1 or job.get("ended") or
                b.get("kind") != "ChatRequest" or b.get("stage") != "waiting"):
            return False
        mode = "request_brain_chat" if "binding" in b else "request_chat"
        try:
            tool = self.core.mcp.declared(self.person)[mode][0]["id"]
        except KeyError:
            return False   # its tool is no longer declared: refused, kept apart until the tools change
        try:
            args = {k: b[k] for k in ("thread", "prompt", "request")}
            if "binding" in b:
                args["binding"] = b["binding"]
            at, proof = b["submission"].split(".")
            at = int(at)
            proof.encode("ascii")   # a proof is hex: compare_digest refuses any other text
        except (AttributeError, KeyError, ValueError):
            return False
        expected = self.core.session_submission(self.person, tool, args, at)
        if not hmac.compare_digest(expected, proof):
            return False
        key = self.core.toolsession.input_key_text(tool, {"args": [b["thread"], b["request"]]})
        return self.core.seedkeys.key_id(self.person, key) == job["id"]

    def writable(self, thread):
        record = self.get(thread)
        return (record.get("by") == self.person and not record.get("ended") and record.get("can_change")
                and body(record).get("kind") == "ChatThread" and self.core.core_setting("worker_on") is True)

    def brain_turn(self, job, progress, activity):
        """One browser-attested turn, with a separate non-elevated MCP session."""
        b, jid = body(job), job["id"]
        binding = json.loads(b["binding"])
        created = int(b["submission"].split(".")[0])
        session = self.core.toolsession.new_session(self.person)
        connection, model = binding["connection"], binding["model"]
        params = dict(operation="chat_tools", consent_revision=binding["consent_revision"])
        steps = []

        def check():
            if not self.writable(b["thread"]):
                raise AgentRefused("changed")
            profiles = list(self.find("ModelProfile"))
            if selection(profiles, self.person, "chat") != (connection, model) or not any(
                    p["id"] == binding["profile"] and p["by"] == self.person and
                    body(p).get("role") in ("chat", "default") and body(p).get("model") == model and
                    body(p).get("connection") == connection and not p.get("ended") for p in profiles):
                raise AgentRefused("changed")

        def consent():
            check()
            if signed(self.core.worker, self.person, connection, jid, created, model, **params).get("ready") is not True:
                raise AgentRefused("changed")

        def rpc(name=None, args=None, approved=None):
            # Inspect the resolved call immediately before execution, including nested call_tool.
            def guard(actual, tool, ops, opened):
                action = {"name":actual, "arguments":args}
                if tool:
                    action.update(tool=tool["id"], rev=tool["rev"])
                if opened:
                    action.update(record=opened.id, record_rev=opened.rev)
                if actual in self.core.SESSION_WORKERS.get(self.person, ()):
                    raise self.core.Fail(403, "Use the dedicated submission form")
                if tool and self.core.toolsession.is_read_tool(ops):
                    if any(x["op"] in ("connection", "stream", "get_bytes") for x in ops):
                        raise self.core.Fail(403, "Interactive read required")
                    if approved is None:
                        return
                    raise AgentRefused("changed")
                if approved is not None:
                    if action != approved:
                        raise AgentRefused("changed")
                    return
                if not tool and actual in ("whoami","get_node","get_nodes","find","walk"):
                    return
                raise Proposal(action)

            state = self.core.thread_state()
            try:
                self.bind(session)
                self.core.not_ended(self.person)
                if name is None:
                    return self.core.mcp.handle(self.person, {"jsonrpc":"2.0", "id":1,
                        "method":"tools/list"}, session=session)["result"]["tools"]
                inputs = dict(args)
                if approved:
                    inputs["request_id"] = "confirm-" + b["request"]
                return self.core.mcp.call_tool(self.person, name, inputs, session=session, guard=guard)
            finally:
                self.core.take_thread_state(state)

        consent()
        prompt = b["prompt"]
        if binding.get("record"):
            record = self.get(binding["record"])
            if record["id"] != binding["record"] or record.get("ended"):
                raise AgentRefused("changed")
            self.core.toolsession.open_in_session(self.person, session, record["id"])
            prompt += "\nSelected Brain record UUID: " + record["id"]
        if "approve" in binding:
            action = binding["approve"]
            prior = self.get(b["request"])
            original = body(prior)
            saved = json.loads(original["activity"])
            proof = self.core.session_submission(self.person, "proposal:" + prior["id"],
                [b["thread"], original["binding"], action], 0)
            if (not hmac.compare_digest(proof, saved["proof"]) or prior["by"] != self.person or prior.get("ended") or original.get("kind") != "ChatRequest"
                    or original.get("stage") != "done" or original["thread"] != b["thread"]
                    or saved["proposal"] != action
                    or json.loads(original["binding"]) != {k:v for k,v in binding.items() if k != "approve"}
                    or action["name"] not in {t["name"] for t in rpc()}):
                raise AgentRefused("changed")
            rpc(action["name"], action["arguments"], action)
            activity({"steps":["Completed · " + action["name"]]})
            return {"content":[{"type":"text","text":"Completed · " + action["name"]}]}
        def proposal(action):
            proof = self.core.session_submission(self.person, "proposal:" + jid,
                [b["thread"], b["binding"], action], 0)
            activity({"steps":steps[-8:], "proposal":action, "proof":proof})
            return {"content":[{"type":"text","text":"Review the proposed action before applying it. No change has been made."}]}

        identity = (self.core.worker, self.person, connection, jid, created, model)
        return model_loop(self.core, identity, params, prompt, check, consent, rpc, progress,
                          activity, steps, proposal=proposal)

    def answer(self, job):
        if not self.valid(job):
            if not self.refused or len(self.refused) >= self.REFUSED_MAX:
                self.refused, self.refused_under = set(), self.request_tools()   # the tools it was refused under
            self.refused.add(job["id"])
            return
        b, jid = body(job), job["id"]
        self.bind(self.core.toolsession.new_session(self.person))
        try:
            rev = self.call("claim_chat_request", record=jid, rev=1, next="Preparing reply")["rev"]
            failure = "Choose one personal chat or default model in Models."

            def progress(text):
                nonlocal rev
                if not self.writable(b["thread"]):
                    raise ValueError("thread unavailable")
                rev = self.call("chat_progress", job=jid, rev=rev, draft=text)["rev"]

            try:
                profile = selection(self.find("ModelProfile"), self.person, "chat")
                if not profile:
                    raise ValueError()
                failure = "This conversation is no longer available."
                if not self.writable(b["thread"]):
                    raise ValueError()
                connection, model = profile
                failure = "Could not finish the reply. Check the connection before trying again."
                def activity(data):
                    nonlocal rev
                    rev = self.call("chat_activity", job=jid, rev=rev, activity=json.dumps(data, ensure_ascii=False))["rev"]

                if "binding" in b:
                    answer = self.brain_turn(job, progress, activity)
                else:
                    answer = signed(self.core.worker, self.person, connection, jid,
                                    int(b["submission"].split(".")[0]), model, operation="chat", progress=progress,
                                    messages=[{"role":"user", "content":b["prompt"]}], max_tokens=1024)
                failure = "Could not attach the reply to this chat."
                text = "\n".join(block["text"] for block in answer["content"]).strip()
                if not text or len(text) > 4000 or not self.writable(b["thread"]):
                    raise ValueError()
                self.call("reply_chat", thread=b["thread"], text=text, request_id=jid)
            except Exception as exc:
                logging.warning("Chat reply failed: %s", type(exc).__name__)
                if isinstance(exc, AgentRefused):
                    failure = CHAT_FAILURES.get(exc.args[0], failure)
                self.call("fail_chat_request", record=jid, rev=rev, next=failure)
                return
            self.call("finish_chat_request", record=jid, rev=rev, next="Reply saved")
        finally:
            self.bind()

    def poll(self, written):
        self.bind()
        look = Look(written, "ChatRequest")
        while True:
            try:
                if self.core.core_setting("worker_on") is True:
                    if self.refused and self.request_tools() != self.refused_under:   # read only while something is refused
                        self.refused, look = set(), Look(written, "ChatRequest")
                    if look.due():
                        failed = False
                        for job in self.find("ChatRequest", skip=self.refused, stage="waiting"):
                            try:
                                self.answer(job)
                            except Exception:
                                failed = True
                                logging.warning("Chat request unavailable")
                        if not failed:
                            look.done()
            except Exception:
                logging.warning("Chat queue unavailable")
            time.sleep(1)
