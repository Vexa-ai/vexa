"""Ask one brain everything and write down what it says."""
import datetime
import json
import re

import questions
import same
from questions import SAMPLE
from world import ALL, key_id

PLACE = re.compile(r"\{([a-z][^{}\"]*)\}")
PAGES = 40


class Asker:
    def __init__(self, world):
        self.world, self.brain, self.said = world, world.brain, {}
        self.names = {}
        self.sessions = {}

    def know(self):
        """The name of every id: the made records by their own names, a package's by its key's id, which is the same in both brains."""
        self.names = {i: "@" + name for name, i in list(self.world.made.items()) + list(self.world.people.items())}
        self.names[ALL] = "@all"
        for (i,) in self.rows("SELECT id::text FROM node WHERE id::text LIKE '________-____-8%'"):
            self.names.setdefault(i, i)

    def rows(self, sql):
        import psycopg
        with psycopg.connect(self.brain.dsn("owner")) as c:
            return c.execute(sql).fetchall()

    def fill(self, value):
        """`{name}` becomes the id."""
        if isinstance(value, str):
            return PLACE.sub(lambda m: self.id(m[1]), value)
        if isinstance(value, dict):
            return {k: self.fill(v) for k, v in value.items()}
        return [self.fill(v) for v in value] if isinstance(value, list) else value

    def id(self, name):
        owner, _, key = name.partition("'s ")
        return key_id(self.world.people[owner], key) if key else self.world.id(name)

    def keep(self, question, status, answer):
        now = datetime.datetime.now(datetime.timezone.utc)
        self.said[question] = (status, same.plain(answer, self.names, now))

    def get(self, who, name, path):
        """One question; a list is read on to its end, and that it came in the same pages counts too."""
        token = self.world.tokens.get(who)
        path, more = self.fill(path), None
        for page in range(PAGES):
            status, answer = self.brain.ask("GET", path + (("&cursor=" + more) if more else ""), token=token)
            self.keep("%s: %s%s" % (who or "nobody", name, ", page %d" % (page + 1) if page else ""), status, answer)
            more = answer.get("cursor") if status == 200 and isinstance(answer, dict) and path.startswith(("/v1/find", "/v1/walk", "/v1/search")) else None
            if not more:
                return

    def reads(self):
        for who in (None, *SAMPLE):
            for name, path in questions.reads():
                self.get(who, name, path)

    def who_sees_what(self):
        """Every person of the sample against every record there is: seen or not, and whether they may change it."""
        ids = [i for (i,) in self.rows("SELECT id::text FROM node ORDER BY id")]
        for who in SAMPLE:
            for i in ids:
                status, answer = self.brain.ask("GET", "/v1/node/%s?include=grants&facts_limit=1" % i, token=self.world.tokens[who])
                self.said["%s sees %s" % (who, self.names.get(i, "<new id>"))] = (status, {"can_change": answer.get("can_change")} if status == 200 else {})

    def rpc(self, who, method, params):
        head = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
        status, answer = self.brain.ask("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, self.world.tokens.get(who), head)
        if status == 200 and isinstance(answer, dict):
            answer = answer.get("result", answer)
            if isinstance(answer, dict) and answer.get("isError"):
                told = answer.get("structuredContent") or {}
                return told.get("status", 400), told
            if isinstance(answer, dict) and "structuredContent" in answer:
                answer = answer["structuredContent"]
        return status, answer

    def tools(self):
        for who in (None, *SAMPLE):
            say = who or "nobody"
            self.keep(say + ": mcp begins", *self.rpc(who, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "same", "version": "1"}}))
            self.keep(say + ": tools offered", *self.rpc(who, "tools/list", {}))
            for name, tool, given in questions.asks():
                self.keep("%s: tool %s" % (say, name), *self.rpc(who, "tools/call", {"name": tool, "arguments": self.fill(given)}))

    def tool_writes(self):
        for n, (who, tool, given, name) in enumerate(questions.TOOLS):
            status, answer = self.rpc(who, "tools/call", {"name": tool, "arguments": self.fill(given)})
            if name:
                made = answer["results"][0]["id"] if status == 200 else None
                if not made:
                    raise RuntimeError("%s: %s made nothing: %s %s" % (self.brain.name, tool, status, json.dumps(answer)[:400]))
                self.world.made[name], self.names[made] = made, "@" + name
            self.keep("%s: tool write %d %s" % (who, n + 1, tool), status, answer)

    def writes(self):
        for n, (who, name, method, path, body) in enumerate(questions.writes()):
            status, answer = self.brain.ask(method, self.fill(path), self.fill(body), self.world.tokens.get(who))
            self.keep("%s: write %d %s" % (who or "nobody", n + 1, name), status, answer)

    def doors(self, paths):
        """Every address of the contract, by nobody, a person and the operator, with nothing in it: what is refused stays refused."""
        for path, methods in paths:
            for method in methods:
                for who in (None, "ann", "operator"):
                    at = path.replace("{id}", "00000000-0000-4000-8000-0000000000ff").replace("{rev}", "1").replace("{rest}", "nothing")
                    status, answer = self.brain.ask(method.upper(), at, None if method == "get" else {}, self.world.tokens.get(who))
                    self.keep("%s: door %s %s" % (who or "nobody", method.upper(), path), status, {} if status < 300 and method == "get" else answer)

    def tables(self):
        """What the brain holds now: the three tables, without their times and numbers."""
        now = datetime.datetime.now(datetime.timezone.utc)
        tell = lambda v: same.plain(v, self.names, now)
        for i, body, rev in self.rows("SELECT id::text, body, rev FROM node"):
            name = self.names.get(i)
            if name:
                self.said["record " + name] = (200, {"rev": rev, "body": tell(body)})
        links = sorted("%s -%s-> %s%s" % (tell(s), k, tell(d), " until" if u else "") for s, k, d, u in self.rows("SELECT src::text, kind, dst::text, until IS NOT NULL FROM link"))
        self.said["all links"] = (200, links)
        self.said["how many facts of each sort"] = (200, {str(k): n for k, n in self.rows(
            "SELECT concat_ws(' ', regexp_replace(source, '^git:[0-9a-f]+', 'git:<commit>'), body->>'op', body->>'kind'), count(*) FROM fact GROUP BY 1")})
