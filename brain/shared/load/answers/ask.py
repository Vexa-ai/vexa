"""What does one Brain say to all of it?   Runs beside it.

    python -m answers.ask whole   < {"tasks": n}                           fills a Brain of today, asks it everything -> {question: [status, answer]}
    python -m answers.ask fill    < {"tasks", "people", "keys"}            fills a Brain of before -> what was made
    python -m answers.ask moved   < {"made", "people", "keys" or not}      asks what both can be asked. With `keys` it is the Brain of before
"""
import datetime
import json
import sys

from answers import questions, same
from answers.questions import SAMPLE
from answers.world import ALL, PEOPLE, World

PAGES = 40              # read of one list at the most
LISTS = ("/v1/find", "/v1/walk")


NOBODYS = "keeper"          # of a Brain of before: the first one is no person. After the move «all» acts by it, and nobody has a key of it


class Asker:
    """`alike`: only what a Brain of before and one of today can both say is kept of an answer."""

    def __init__(self, world, alike): self.world, self.brain, self.alike, self.said, self.names = world, world.brain, alike, {}, {}

    def asks(self, who): return who is None or who in self.brain.key_of

    def know(self):
        """The name of every id: made records and people by their own; any other with a name in the Brain by its id, which is the same in both."""
        self.names = {id: "@" + name for name, id in [*self.world.made.items(), *self.brain.people.items()]}
        self.names[ALL] = "@all"
        for (id,) in self.brain.rows("SELECT id::text FROM node WHERE id::text LIKE '________-____-8%'"):
            self.names.setdefault(id, id)

    def keep(self, question, status, answer):
        if self.alike:
            answer = same.alike(status, answer)
        self.said[question] = (status, same.plain(answer, self.names, datetime.datetime.now(datetime.timezone.utc)))

    def get(self, who, name, path):
        """One question; a list is read on to its end, and that it came in the same pages counts too. Not so when it is asked of a Brain of before: then it is one list."""
        path, more, so_far = self.world.filled(path), "", {"nodes": [], "missing": []}
        for page in range(PAGES):
            status, answer = self.brain.ask(who, "GET", path + more)
            if self.alike and status == 200 and "nodes" in answer:
                answer = {**answer, **{name: so_far[name] + answer.get(name, []) for name in so_far}}
                so_far, page = {name: answer[name] for name in so_far}, 0
            self.keep("%s: %s%s" % (who or "nobody", name, ", page %d" % (page + 1) if page else ""), status, answer)
            if status != 200 or not path.startswith(LISTS) or not answer.get("next"):
                return
            more = "&after=" + answer["next"]

    def reads(self):
        for who in filter(self.asks, (None, *SAMPLE)):
            for name, path in questions.reads() + ([] if self.alike else questions.reads_of_today()):
                self.get(who, name, path)

    def who_sees_what(self):
        """Every person of the sample against every record that was made: seen or not, and whether they may change it."""
        for who in filter(self.asks, SAMPLE):
            for name, id in [*self.world.made.items(), *self.brain.people.items()]:
                status, answer = self.brain.ask(who, "GET", "/v1/node/" + id)
                self.said["%s sees @%s" % (who, name)] = (status, {"may_change": answer["may_change"]} if status == 200 else {})

    def writes(self):
        for n, (who, name, body) in enumerate(questions.writes(), 1):
            if self.asks(who): self.keep("%s: write %d %s" % (who or "nobody", n, name), *self.brain.ask(who, "POST", "/v1/batch", self.world.filled(body)))

    def installs(self):
        for when, (status, answer) in self.brain.installs():
            self.keep("installed: " + when, status, answer)

    def tools(self):
        for who in SAMPLE:
            status, offered = self.brain.agent(who, "tools/list", {})
            each = offered.pop("tools", []) if status == 200 else []
            self.keep(who + ": Tools offered", status, [tool["name"] for tool in each])
            for tool in each:                            # one by one, so that a Tool which was meant to change hides no other
                self.keep("%s: offered %s" % (who, tool["name"]), 200, tool)
        for who, name, tool, inputs in questions.tools():
            self.keep("%s: Tool %s, %s" % (who, tool, name), *self.brain.agent(who, "tools/call", {"name": tool, "arguments": self.world.filled(inputs)}))

    def doors(self):
        """Every address, by nobody, a person and the first Keeper, with nothing in it: what is refused stays refused."""
        from answers.today import doors
        for method, path in doors():
            at = path.replace("{id}", "00000000-0000-4000-8000-0000000000ff").replace("{rev}", "1").replace("{", "").replace("}", "")
            for who in (None, "ann", "keeper"):
                status, answer = self.brain.ask(who, method, at, None if method == "GET" else {})
                self.keep("%s: door %s %s" % (who or "nobody", method, path), status, {} if status < 400 else answer)

    def tables(self):
        """What the Brain holds of the made records now, without times and numbers."""
        for id, body, rev in self.brain.rows("SELECT id::text, body, rev FROM node"):
            if id in self.world.made.values():
                self.keep("record " + self.names[id], 200, {"id": id, "rev": rev, "body": body if isinstance(body, dict) else json.loads(body)})
        made = set(self.world.made.values())
        links = [(src, dst, kind) for src, dst, kind in self.brain.rows("SELECT src::text, dst::text, kind FROM link WHERE kind < 7") if src in made or dst in made]
        for link in sorted("%s -%d-> %s" % (self.names.get(src, "<new id>"), kind, self.names.get(dst, "<new id>")) for src, dst, kind in links):
            self.said["link " + link] = (200, {})


def main(what):
    given = json.load(sys.stdin)
    if "keys" in given:
        from answers.before import Before
        brain = Before(given["people"], {name: key for name, key in given["keys"].items() if what == "fill" or name != NOBODYS})
    else:
        from answers.today import Today
        brain = Today(given.get("people") or Today.accounts(PEOPLE), mute=NOBODYS if what == "moved" else None)
    world = World(brain, given.get("made"))
    if what == "fill":
        brain.accounts(PEOPLE)
        print(json.dumps(world.fill(given["tasks"])))
        return
    asker = Asker(world, alike=what == "moved")
    if what == "whole":
        world.fill(given["tasks"])
        asker.installs()
    asker.know()
    asker.reads()
    asker.who_sees_what()
    if what == "whole":
        asker.tools()
    asker.writes()
    if what == "whole":
        asker.doors()
    asker.know()
    asker.tables()
    print(json.dumps(asker.said))


if __name__ == "__main__":
    main(sys.argv[1])
