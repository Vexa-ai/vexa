"""The made company both brains get: people, groups, records, shares and ends, written through the API as its people.

Every record is made under a key, so it has the same id in both brains. Nothing goes around a rule: a write that is refused here stops
the comparison, since two brains that hold different data cannot be compared.
"""
import hashlib
import random

ALL = "00000000-0000-0000-0000-000000000001"
KEYS = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"
WORDS = "amber birch cedar delta ember fjord grove harbor island juniper kettle lantern meadow north orchard pebble quartz river stone timber".split()
PEOPLE = {name: "0aa00000-0000-4000-8000-0000000001%02d" % n
          for n, name in enumerate(("ann", "bob", "cat", "dan", "eve", "fay", "gus", "stranger"), 1)}


def key_id(person, key):
    """The id a record gets that `person` makes under `key`."""
    h = bytearray(hashlib.sha256(("%s:%s:%s" % (KEYS, person, key)).encode()).digest()[:16])
    h[6], h[8] = (h[6] & 15) | 128, (h[8] & 63) | 128
    t = h.hex()
    return "-".join((t[:8], t[8:12], t[12:16], t[16:20], t[20:]))


class World:
    def __init__(self, brain, operator, tasks):
        self.brain, self.tasks = brain, tasks
        self.people = dict(PEOPLE, operator=operator)
        self.tokens = {name: brain.token(who) for name, who in self.people.items()}
        self.made = {}

    def id(self, name):
        return self.people.get(name) or (ALL if name == "all" else self.made[name])

    def must(self, who, method, path, body, ok=(200, 201)):
        status, answer = self.brain.ask(method, path, body, self.tokens[who])
        if status not in ok:
            raise RuntimeError("%s: the made data was refused: %s %s as %s: %s %s" % (self.brain.name, method, path, who, status, str(answer)[:400]))
        return answer

    def record(self, who, name, body):
        answer = self.must(who, "POST", "/v1/node", {"key": name, "body": body})
        self.made[name] = answer["id"]
        if answer["id"] != key_id(self.people[who], name):
            raise RuntimeError("%s: %s got another id than its key gives: %s" % (self.brain.name, name, answer["id"]))

    def link(self, who, src, kind, dst, **more):
        self.must(who, "POST", "/v1/link", dict({"src": self.id(src), "dst": self.id(dst), "kind": kind}, **more))

    def unlink(self, who, src, kind, dst):
        self.must(who, "DELETE", "/v1/link", {"src": self.id(src), "dst": self.id(dst), "kind": kind})

    def group(self, who, name, *members):
        self.record(who, name, {"kind": "Group", "name": name})
        self.link(who, name, "see", name)
        for member in members:
            self.join(who, member, name)

    def join(self, owner, member, group):
        """A member link needs both sides: the owner lends the right, the person joins, the owner takes it back."""
        if owner != member:
            self.link(owner, member, "change", group, until="2099-01-01T00:00:00Z")
        self.link(member, member, "member", group)
        if owner != member:
            self.unlink(owner, member, "change", group)
        self.link(member, group, "see", member)

    def fill(self):
        # what lists of a Task may be ordered by; no package says it, so the operator does
        self.must("operator", "POST", "/v1/node", {"key": "type:Task", "body": {"kind": "Type", "name": "Task", "label": "Task", "fields": {}, "links": [],
                                                                               "list_orders": ["due", "rank", "name", "state"]}})
        for name, who in PEOPLE.items():
            if name != "stranger":              # signed in, and never made a record
                self.must(name, "POST", "/v1/node", {"id": who, "body": {"kind": "Person", "name": name.title(), "email": name + "@example.com"}})
        self.group("ann", "company", "ann", "bob", "cat", "dan")
        self.group("ann", "team", "ann", "bob")
        self.group("cat", "sales", "cat", "dan")
        self.link("ann", "team", "member", "company")
        self.records()
        self.shares()
        self.ends()
        return self

    def records(self):
        r = random.Random(1)
        for name in ("library", "folder", "deep", "private"):
            self.record("ann", name, {"kind": "Collection", "name": name})
        self.link("ann", "folder", "in", "library")
        self.link("ann", "deep", "in", "folder")
        for n in range(self.tasks):
            who = ("ann", "bob", "cat", "eve")[n % 4]
            words = " ".join(r.sample(WORDS, 3))
            body = {"kind": "Task", "name": "%s %d" % (words, n), "rank": r.randrange(20), "state": r.choice(["open", "done", "late"]),
                    "due": "2026-%02d-%02dT10:00:00Z" % (r.randrange(1, 13), r.randrange(1, 28)), "about": " ".join(r.choices(WORDS, k=r.choice([5, 20, 200])))}
            if n % 11 == 0:
                body.pop("due")
            if n % 13 == 0:
                body["rank"] = r.randrange(20) + 0.5
            self.record(who, "task%d" % n, body)
            if n % 3 == 0:
                self.must(who, "POST", "/v1/fact", {"node": self.id("task%d" % n), "body": {"kind": "said", "text": words, "n": n}, "source": "made"})
            if n % 8 == 0:                       # ann's own: 0, 4, 8, ...
                self.link("ann", "task%d" % n, "in", ("library", "folder", "deep", "private")[n // 8 % 4])
        self.record("ann", "odd names", {"kind": "Task", "name": "Ünï – \"quoted\" 雪 100% _a_", "rank": 0, "state": "open"})
        self.record("bob", "plain text", {"text": "a record of no kind, with amber in it"})
        self.record("ann", "edited", {"kind": "Task", "name": "edited once", "rank": 1, "state": "open"})
        self.must("ann", "PUT", "/v1/node/" + self.id("edited"), {"rev": 1, "body": {"kind": "Task", "name": "edited twice", "rank": 2, "state": "done"}})
        for n in range(8):
            self.record(("ann", "cat")[n % 2], "errand%d" % n, {"kind": "Errand", "name": "errand %d" % n, "rank": n * 3, "state": ("open", "done")[n % 3 == 0]})
        self.record("ann", "queue", {"kind": "Queue", "name": "queue"})
        for n in range(3):
            self.record("ann", "work%d" % n, {"kind": "Work", "n": n})
            self.link("ann", "work%d" % n, "in", "queue")

    def shares(self):
        self.link("ann", "company", "see", "library")            # what is in it, at any depth, is seen with it
        self.link("ann", "team", "change", "task0")
        self.link("ann", "operator", "change", "task4")
        self.link("operator", "all", "see", "task4")             # only an operator makes a record public
        self.unlink("ann", "operator", "change", "task4")
        self.link("bob", "ann", "see", "task1")
        self.link("bob", "eve", "change", "task5")
        self.link("ann", "fay", "see", "task12", until="2099-01-01T00:00:00Z")
        self.link("cat", "sales", "see", "task2")
        self.link("cat", "company", "see", "task6")
        self.link("ann", "gus", "see", "task0")
        self.unlink("ann", "gus", "see", "task0")                 # had it, has it no more

    def ends(self):
        self.must("ann", "POST", "/v1/batch", {"ops": [{"op": "end", "id": self.id("task16"), "reason": "obsolete"}]})
        self.must("cat", "POST", "/v1/batch", {"ops": [{"op": "end", "id": self.id("task6"), "reason": "mistake"}]})
        self.must("cat", "POST", "/v1/batch", {"ops": [{"op": "unend", "id": self.id("task6"), "reason": "restored"}]})
