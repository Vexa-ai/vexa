"""The made company both Brains get: people, Groups, records, Rights and ends, written through the API as its people.

Every record is made under a name, so it has the same id in both. Nothing goes around a rule: a write that is refused here stops the comparison,
since two Brains that hold different data cannot be compared. The operations are those of today; before.py knows how they were said before.
"""
import random
import re

ALL = "00000000-0000-0000-0000-000000000001"     # as in core/sql/nodes/caller.sql#core_all_group
STATES, ORDERS = ("open", "done", "late"), ("rank", "due", "name", "state")      # of a Task; and what a list of them may be ordered by
WORDS = "amber birch cedar delta ember fjord grove harbor island juniper kettle lantern meadow north orchard pebble quartz river stone timber".split()
PEOPLE = {name: "0aa00000-0000-4000-8000-0000000001%02d" % n
          for n, name in enumerate(("ann", "bob", "cat", "dan", "eve", "fay", "gus", "stranger"), 1)}
PLACE = re.compile(r"\{([a-z][^{}\"]*)\}")


class World:
    """`brain` is a Today or a Before. `made`: {the name of a record: its id}."""

    def __init__(self, brain, made=None): self.brain, self.made = brain, dict(made or {})

    def id(self, name): return self.brain.people.get(name) or (ALL if name == "all" else self.made[name])

    def filled(self, value):
        """`{name}` becomes the id."""
        if isinstance(value, str): return PLACE.sub(lambda m: self.id(m[1]), value)
        if isinstance(value, dict): return {k: self.filled(v) for k, v in value.items()}
        return [self.filled(v) for v in value] if isinstance(value, list) else value

    def write(self, who, *ops):
        status, answer = self.brain.ask(who, "POST", "/v1/batch", self.filled({"ops": list(ops)}))
        if status != 200:
            raise RuntimeError("the made data was refused: %s as %s: %s %s" % (ops, who, status, str(answer)[:400]))
        return answer["results"]

    def record(self, who, name, body): self.made[name] = self.write(who, {"op": "make", "key": name, "body": body})[0]["id"]

    def link(self, who, src, kind, dst, **more): self.write(who, {"op": "link", "src": "{%s}" % src, "dst": "{%s}" % dst, "kind": kind, **more})

    def unlink(self, who, src, kind, dst): self.write(who, {"op": "unlink", "src": "{%s}" % src, "dst": "{%s}" % dst, "kind": kind})

    def group(self, who, name, *members):
        self.record(who, name, {"kind": "Group", "name": name})
        self.link(who, name, "see", name)
        for member in members:
            for by, op in self.brain.join(who, member, name):
                self.write(by, op)

    def fill(self, tasks):
        """`tasks`: how many records. -> what was made"""
        self.group("ann", "company", "ann", "bob", "cat", "dan")
        self.group("ann", "team", "ann", "bob")
        self.group("cat", "sales", "cat", "dan")
        self.link("ann", "team", "member", "company")
        self.records(tasks)
        self.shares()
        self.ends()
        return self.made

    def records(self, tasks):
        r = random.Random(1)
        for name in ("library", "folder", "deep", "private"):
            self.record("ann", name, {"kind": "Collection", "name": name})
        self.link("ann", "folder", "in", "library")
        self.link("ann", "deep", "in", "folder")
        for n in range(tasks):
            who = ("ann", "bob", "cat", "eve")[n % 4]
            words = " ".join(r.sample(WORDS, 3))
            body = {"kind": "Task", "name": "%s %d" % (words, n), "rank": r.randrange(20), "state": r.choice(STATES),
                    "due": "2026-%02d-%02dT10:00:00Z" % (r.randrange(1, 13), r.randrange(1, 28)), "about": " ".join(r.choices(WORDS, k=r.choice([5, 20, 200])))}
            if n % 11 == 0:
                body.pop("due")
            if n % 13 == 0:
                body["rank"] = r.randrange(20) + 0.5
            self.record(who, "task%d" % n, body)
            if n % 3 == 0:
                self.write(who, {"op": "add_fact", "node": "{task%d}" % n, "body": {"kind": "said", "text": words, "n": n}, "source": "made"})
            if n % 8 == 0:                       # ann's own: 0, 4, 8, ...
                self.link("ann", "task%d" % n, "in", ("library", "folder", "deep", "private")[n // 8 % 4])
        self.record("ann", "odd names", {"kind": "Task", "name": "Ünï – \"quoted\" 雪 100% _a_", "rank": 0, "state": "open"})
        self.record("bob", "plain text", {"kind": "Text", "text": "a record of another Kind, with amber in it"})
        self.record("ann", "edited", {"kind": "Task", "name": "edited once", "rank": 1, "state": "open"})
        self.write("ann", {"op": "edit", "id": "{edited}", "rev": 1, "change": {"body": {"kind": "Task", "name": "edited twice", "rank": 2, "state": "done"}}})
        for n in range(8):
            self.record(("ann", "cat")[n % 2], "errand%d" % n, {"kind": "Errand", "name": "errand %d" % n, "rank": n * 3, "state": ("open", "done")[n % 3 == 0]})

    def shares(self):
        self.link("ann", "company", "see", "library")            # what is in it, at any depth, is seen with it
        self.link("ann", "team", "change", "task0")
        self.link("ann", "keeper", "change", "task4")
        self.link("keeper", "all", "see", "task4")               # only a Keeper of the Brain makes a record public
        self.unlink("ann", "keeper", "change", "task4")
        self.link("bob", "ann", "see", "task1")
        self.link("bob", "eve", "change", "task5")
        self.link("ann", "fay", "see", "task12", until="2099-01-01T00:00:00Z")
        self.link("cat", "sales", "see", "task2")
        self.link("cat", "company", "see", "task6")
        self.link("ann", "gus", "see", "task0")
        self.unlink("ann", "gus", "see", "task0")                 # had it, has it no more

    def ends(self):
        self.write("ann", {"op": "end", "id": "{task16}"})
        self.write("cat", {"op": "end", "id": "{task6}"})
        self.write("cat", {"op": "bring_back", "id": "{task6}"})
