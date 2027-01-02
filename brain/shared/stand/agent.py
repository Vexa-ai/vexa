"""An agent that does any job by the contract `jobs` and knows nothing else: it takes the job, asks the model of the job, calls what the model names, and says that it is done.
It writes nothing by itself and looks at nothing twice. A job that lasts it leaves to others for as long as what it follows
goes on. Once that is over it has the model write the one text of it, and nothing of the single lines."""

import json
import time
import uuid

MOST_TURNS = 30             # questions to the model for one job: it ends also with a model that never says that it is done
LOOK_AGAIN = 2                  # seconds until it asks again whether what a job follows is over
MODEL_TOOL, SEARCH = "brain_mcp", "public_web_search"          # as in shared/contracts/broker/inference.schema.json#tool_call/properties/name/enum


class StandInAgent:
    """ask(method, path, body, key) -> what has .status and .body: that of StandInBrain, or of a real one. key: opens /v1/job."""

    def __init__(self, ask, key): self.ask, self.key, self.leaves = ask, key, {}         # leaves: a job that lasts -> when to look at it again

    def work_until(self, stop):
        """stop: a threading.Event."""
        while not stop.is_set():
            if not self.does_what_waits(): stop.wait(0.2)

    def does_what_waits(self):
        """-> how many jobs it did."""
        said = self.ask("GET", "/v1/job?seconds=1", None, self.key)
        waiting = [one["node"] for one in said.body["jobs"] if self.leaves.get(one["node"], 0) <= time.monotonic()] if said.status == 200 else []
        return sum(self._does(node) for node in waiting)

    def _does(self, node):
        took = self.ask("POST", "/v1/job", {"node": node}, self.key)
        if took.status != 201: return False
        key, job = took.body["key"], took.body["job"]
        said = self._tells_what_came_of_it(key, job) if job["follows"] else self._talks(key, job)
        if said is None and job["follows"]: self.leaves[node] = time.monotonic() + LOOK_AGAIN
        self._calls(key, job["tools"]["put_down" if said is None else "done"], {} if said is None else {"said": said})
        return said is not None

    def _tells_what_came_of_it(self, key, job):
        """The model of such a job gets no Tools. Its first line is the short one. -> what it said. None: what the job follows goes on, or the model gives no answer now."""
        follows, recap = job["follows"], job["listens"]["recap"]
        heard = self._calls(key, follows["hear"], {"node": follows["node"], "wait": 0}).get("result", {}).get("structuredContent", {})
        if not heard.get("over"): return None
        answer = self._asks_model(key, [{"role": "user", "content": json.dumps({"title": job["title"], "heard": heard})}], [])
        if answer is None: return None
        said = "".join(block["text"] for block in answer["content"] if block["type"] == "text")
        line, _, text = said.partition("\n")
        rev = self._calls(key, "open_many", {"nodes": [follows["node"]], "fields": ["kind"]})["result"]["structuredContent"]["nodes"][0]["rev"]
        knows = {"node": follows["node"], "rev": rev, "line": line, "text": text or line}
        self._calls(key, recap["tool"], {name: knows[what] for name, what in recap["inputs"].items()})
        return said

    def _talks(self, key, job):
        """-> the last text of the model. None: it gives no answer now, so the job waits again."""
        first = {"type": "tool_use", "id": "first", "name": MODEL_TOOL, "input": {"method": "tools/list"}}       # what a job says is long, and stands where an answer of a Tool may
        messages = [{"role": "user", "content": "Do this job."}, {"role": "assistant", "content": [first]}, _came_of(first, {name: job[name] for name in ("title", "how", "about")})]
        for _ in range(MOST_TURNS):
            answer = self._asks_model(key, messages, [MODEL_TOOL, *([SEARCH] if job["search"] and not job.get("once") else [])])
            if answer is None: return None
            call = next((block for block in answer["content"] if block["type"] == "tool_use"), None)
            if call is None: return "".join(block["text"] for block in answer["content"] if block["type"] == "text") or "Done."
            if call["name"] == SEARCH: came = self._asks_model(key, [{"role": "user", "content": job["search"]}], [SEARCH])
            else: came = self._calls(key, call["input"]["name"], call["input"]["arguments"])
            messages += [{"role": "assistant", "content": answer["content"]}, _came_of(call, came)]
        return None

    def _asks_model(self, key, messages, tools):
        answer = self.ask("POST", "/v1/model", {"messages": messages, "tools": tools, "number": uuid.uuid4().hex}, key)
        return answer.body if answer.status == 200 else None

    def _calls(self, key, tool, inputs):
        question = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": inputs, "_meta": {"brain/request": uuid.uuid4().hex}}}
        return self.ask("POST", "/mcp", question, key).body


def _came_of(call, what): return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call["id"], "content": json.dumps(what)}]}
