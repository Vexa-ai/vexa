"""The jobs of the stand-in Brain: the two of shared/contracts/jobs, who has each of them, their Tools, and what is heard. It keeps what the contract says
of a job; who may see what it does not know: that is tried on the database."""

from typing import NamedTuple

from shared.contracts import examples
from shared.stand.people import id_of

READS = ("work_rules", "meeting_words", "find", "open_many", "open")
WRITES = "write_note"               # the one Tool of the stand-in by which something is written


class No(Exception):
    """A refusal: its status, its one word, and what the Brain says beside it, such as `inputs`."""
    def __init__(self, status, why, **more):
        super().__init__(why)
        self.status, self.why, self.more = status, why, more


class Nothing(Exception):
    """There is nothing yet. `said`: the answer once the wait is over."""
    def __init__(self, said): self.said = said


class JobKey(NamedTuple):
    session: str
    who: str = "job"
    account: str | None = "Anna"


class Job:
    def __init__(self, said):
        self.said, self.node = said, said["node"]
        self.pressed, self.session, self.until, self.place, self.cost = False, None, 0, None, 0
        self.seen_outside = False                                    # somebody sees it outside its Group, so nobody who works by itself writes in it
        self.ended, self.line, self.on_the_way = None, None, []      # how it ended, with which line, and what was said before that


class Jobs:
    def __init__(self, clock):
        self.clock, self.times = clock, 0
        self.keys: dict[str, tuple] = {}                # the text of a key -> its session, and the Node of its job
        self.jobs = {}
        for one in examples.of("jobs", "job"):          # the first of each Node is the usual one, the others are the same in another case
            if one.taken: self.jobs.setdefault(one.value["node"], Job(one.value))
        self.words: dict[str, list] = {}                # Node -> what was said there
        self.over: set = set()                          # the Nodes that are over
        self.switched_off: set = set()                  # the jobs that write nothing before that
        self.notes: dict[str, dict] = {}                # what was written
        self.rules = [{"text": "Write short lines.", "state": "in_use"}, {"text": "Only proposed.", "state": "proposed"}]
        self.done: dict[str, dict] = {}                 # the number of a request -> its answer
        self.calls: list = []                           # (the Node of the job, Tool, inputs)

    # ---- what a test does

    def press(self, node): self.jobs[node].pressed = True

    def hear(self, node, new): self.words.setdefault(node, []).extend(new)

    # ---- /v1/job

    def waiting(self, wait):
        names = [{"node": job.node, "rev": 1, "title": job.said["title"], "for": job.said["for"], "asked_at": "2030-01-01T09:00:00+00:00"}
                 for job in self.jobs.values() if job.pressed and not job.ended and not job.seen_outside and not self._held(job)]
        said = {"jobs": names, "more": False}
        if not names and wait: raise Nothing(said)
        return said

    def take(self, key, node):
        job = self.jobs.get(node)
        if job is None or not job.pressed: raise No(404, "not_found")
        if job.ended: raise No(409, "over")
        if self._held(job): raise No(409, "taken")
        if job.seen_outside: raise No(403, "not_allowed")
        self.times += 1
        job.session, job.until = "session-%d" % self.times, self.clock() + job.said["silence"]
        said = {**job.said, "reached": job.place, "micro_usd": job.cost}
        if key.who == "program": said |= {"model": None, "most_cents": None, "micro_usd": None}
        self.keys["key-of-" + job.session] = job.session, node
        return {"key": "key-of-" + job.session, "until": "2030-01-01T10:00:00Z", "job": said}

    def key(self, text):
        """The key of a job, or None: there is no such key."""
        return JobKey(self.keys[text][0]) if text in self.keys else None

    def _held(self, job): return job.session is not None and self.clock() < job.until

    def at_work(self, session):
        """The job of this session. A key opens nothing once its job is done, put down, or somebody else's."""
        job = next((job for job in self.jobs.values() if job.session == session), None)
        if job is None or not self._held(job): raise No(409, "over")
        return job

    # ---- /mcp

    def mcp(self, session, message):
        job = self.at_work(session)
        if message["method"] == "tools/list": result = {"tools": [self._tool(name) for name in self._offered(job)]}
        else:
            asked = message["params"]
            number = asked.get("_meta", {}).get("brain/request")
            if number is None or number not in self.done:
                try: said = {"structuredContent": self._call(job, asked["name"], asked["arguments"]), "isError": False}
                except No as no: said = {"structuredContent": {"status": no.status, "reason": no.why, "error": "No.", **no.more}, "isError": True}
                if number is None or said["isError"]: return {"jsonrpc": "2.0", "id": message["id"], "result": said}
                self.done[number] = said
            result = self.done[number]
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}

    def _offered(self, job):
        said = job.said
        return [*said["tools"].values(), said["rules"]["tool"], *([said["follows"]["hear"]] if said["follows"] else []), WRITES, "find", "open_many", "open"]

    def _tool(self, name): return {"name": name, "description": name, "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": name in READS}}

    def _call(self, job, name, inputs):
        if name not in self._offered(job): raise No(404, "not_found")
        self._in_form(job, name, inputs)
        self.calls.append((job.node, name, inputs))
        part = next((part for part, tool in job.said["tools"].items() if tool == name), None)
        if part: return self._of_the_job(job, part, inputs)
        if name == job.said["rules"]["tool"]: return _gave({"nodes": [{"id": "r", "body": rule} for rule in self.rules]})
        if name == "open_many": return {"nodes": [self._node(node) for node in inputs["nodes"]], "missing": [], "unread": []}
        if name == "open": return {**self._node(inputs["node"]), "links": [{"id": id_of("Handbook"), "kind": "belongs_to", "way": "out"}, {"id": id_of("Meeting"), "kind": "names", "way": "in"}]}
        if name == WRITES: return self._write(inputs)
        if name == "find": return {"nodes": []}
        return self._heard(job, inputs)

    def _of_the_job(self, job, part, inputs):
        if part == "reached":
            job.until, job.place = self.clock() + job.said["silence"], inputs.get("place", job.place)
            if "said" in inputs: job.on_the_way.append(inputs["said"])
        else:
            job.session = None
            if part != "put_down": job.ended, job.line = part, inputs["said"]
        return _gave({"id": job.node, "rev": 1})

    def _write(self, inputs):
        id = id_of("Page") if inputs.get("on_page") else "%08d-0000-4000-8000-%012d" % (900 + len(self.notes), 900 + len(self.notes))
        self.notes[id] = {"id": id, "rev": self.notes.get(id, {"rev": 0})["rev"] + 1, "body": {"kind": "Note", **inputs}}
        return _gave({"id": id, "rev": self.notes[id]["rev"]})

    def _node(self, id): return self.notes.get(id, {"id": id, "rev": 1, "body": {"kind": "Note", "title": "made up"}})

    def _heard(self, job, inputs):
        """Beside what is new stands what the Brain itself knows: is all over, and is anything written before that."""
        beside = {"over": inputs["node"] in self.over, "live": job.node not in self.switched_off}
        after = int(inputs.get("after", 0))
        new = self.words.get(inputs["node"], [])[after:]
        given = {"items": new, "after": after, "next": after + len(new), "total": after + len(new)}
        wrong = examples.fits("jobs", "jobs.schema.json#/$defs/heard", given)
        if wrong: raise AssertionError("the stand-in answers in a form the contract does not have: %s" % wrong)
        said = {**_gave(given), **beside}
        if not new and inputs["wait"]: raise Nothing({"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": said, "isError": False}})
        return said

    def _in_form(self, job, name, inputs):
        """What an agent says is of the form of the contract, or the test stops."""
        said, form = job.said, None
        if name == said["tools"]["reached"]: form = "reached"
        elif name in (said["tools"]["done"], said["tools"]["failed"]): form = "end"
        elif name == "meeting_words": form = "hear"
        wrong = form and examples.fits("jobs", "jobs.schema.json#/$defs/" + form, inputs)
        if wrong: raise AssertionError("%s was called in a form the contract does not have: %s" % (name, wrong))


def _gave(step):
    """As a Tool of a Package answers. One that is always there gives its answer itself, with no `results` around it."""
    return {"tool": "made-up", "results": [step]}
