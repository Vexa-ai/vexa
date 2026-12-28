"""Web updates: one signed request from a person's page becomes one search and a note with its sources."""
import hmac
import logging
import time

from core.api.agent.answers import body, selection
from core.api.agent.core_door import CoreDoor
from core.api.agent.model_door import ResearchError, signed
from core.api.agent.written import Look


def research_note(answer, model):
    usage = answer["usage"]
    if usage["model"] != model:
        raise ValueError("model changed")
    summary = (f"{model} · {usage['searches']} searches · {usage['input_tokens']} in / "
               f"{usage['output_tokens']} out · ~${usage['micro_usd']/1e6:.4f}")
    paragraphs = []
    for item in answer["content"]:
        paragraph = item["text"] + "\n" + "\n".join(item["sources"])
        if sum(len(p) + 2 for p in paragraphs) + len(paragraph) <= 12000:
            paragraphs.append(paragraph)
    return summary, "\n\n".join(paragraphs)


class Research(CoreDoor):
    """Only browser-submitted jobs. A retry of the same submission can spend once."""
    def valid(self, job):
        b = body(job)
        if (job["by"] != self.person or job["rev"] != 1 or
                (b.get("kind"), b.get("role"), b.get("stage"), b.get("intent")) !=
                ("AgentJob", "web_research", "waiting", "update")):
            return False
        name = "request_web_update"
        try:
            at, proof = b["submission"].split(".")
            at = int(at)
            proof.encode("ascii")   # a proof is hex: compare_digest refuses any other text
            args = dict(about=b["about"], prompt=b["how"], request=b["request"])
        except (AttributeError, KeyError, ValueError):
            return False
        tool = self.core.mcp.declared(self.person)[name][0]
        if not hmac.compare_digest(self.core.session_submission(self.person, tool["id"], args, at), proof):
            return False
        key = self.core.toolsession.input_key_text(tool["id"], {"args": [b["about"], b["request"]]})
        return self.core.seedkeys.key_id(self.person, key) == job["id"]

    def profile(self):
        profiles = list(self.find("ModelProfile"))
        if any(n["by"] == self.person and body(n).get("role") in ("research", "default") for n in profiles):
            return selection(profiles, self.person, "research")
        return selection(profiles, self.person, "meetings")

    def update(self, job):
        """runs one waiting job -> False when it fails its check and stays as it is, so that it holds no look open"""
        try: ok = self.valid(job)
        except KeyError: ok = False   # its tool is no longer declared
        if not ok:
            return False
        jid, b = job["id"], body(job)
        created = int(b["submission"].split(".")[0])
        self.bind(self.core.toolsession.new_session(self.person))
        try:
            rev = self.call("claim_agent_job", record=jid, rev=1, next="Checking web search access")["rev"]
            failure = "Web update stopped. Check model access, search settings and spending limits."
            try:
                profile = self.profile()
                if not profile:
                    raise ResearchError("profile")
                connection, model = profile
                if not self.get(b["about"]).get("can_change") or not self.core.core_setting("worker_on"):
                    raise ResearchError("permission")
                rev = self.call("job_beat", job=jid, rev=rev, said="Searching the web · " + model)["rev"]
                answer = signed(self.core.worker, self.person, connection, jid, created, model,
                                operation="web_search", messages=[{"role":"user", "content":b["how"]}], max_tokens=1024)
                summary, note = research_note(answer, model)
                if not note:
                    failure = "No cited findings returned. " + summary
                    raise ResearchError("empty")
                if not self.get(b["about"]).get("can_change") or not self.core.core_setting("worker_on"):
                    raise ResearchError("permission")
                rev = self.call("save_web_update", job=jid, rev=rev, findings=note, summary=summary)["rev"]
                self.call("finish_agent_job", record=jid, rev=rev, next=summary)
                return
            except ResearchError as error:
                failure = {
                    "profile": "Choose a personal model in Models, then submit again.",
                    "inference_disabled": "Enable web updates on your personal API connection, then submit again.",
                    "old_job": "Connection changed. Submit a new update.",
                    "budget_exceeded": "Insufficient budget for the search reservation. Check your per-run and monthly limits.",
                    "permission": "Check page edit access and worker availability.",
                }.get(str(error), failure)
            except Exception as error:
                logging.warning("Web research stopped (%s)", type(error).__name__)
            self.call("fail_agent_job", record=jid, rev=rev, next=failure)
        finally:
            self.bind()

    def poll(self, written):
        self.bind()
        look = Look(written, "AgentJob")
        while True:
            try:
                if self.core.core_setting("worker_on") is True and look.due():
                    found = False
                    for job in self.find("AgentJob", stage="waiting", intent="update", role="web_research"):
                        try:
                            found = self.update(job) is not False or found
                        except Exception as error:
                            found = True   # tried again at the next look
                            logging.warning("Research job unavailable: %s", type(error).__name__)
                    if not found:
                        look.done()
            except Exception:
                logging.warning("Research queue unavailable")
            time.sleep(10)
