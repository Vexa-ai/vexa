"""How is a Brain of today asked?   In the words of the questions themselves, so they go as they are."""
import json
import os
import shutil
import subprocess
import tempfile

from shared import postgres

from asked import ask
from keys import keys_of
from writer import Writer

PROBE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "probe")
MCP = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
CHANGES = "new,changed,gains,loses"         # what an install may do without a look


class Today:
    """`people`: {name: the id of the Account}. Each has a key but `mute`."""

    def __init__(self, people, mute=None):
        self.people, asks = people, [name for name in people if name != mute]
        self.key_of = dict(zip(asks, keys_of(people[name] for name in asks)))

    def ask(self, who, method, path, body=None): return ask(method, path, body, self.key_of.get(who))

    def rows(self, sql):
        with postgres.connect(os.environ["MIGRATE_DSN"]) as c:
            return c.execute(sql).fetchall()

    # ---- How the made company comes in

    @staticmethod
    def accounts(people):
        """An Account for each, and the first Keeper signs in for the first time."""
        w = Writer()
        for name, id in people.items():
            w.account(id, name.title())
        keeper = w.first_keeper(os.environ["FIRST_KEEPER_EMAIL"])
        w.c.close()
        return dict(people, keeper=keeper)

    @staticmethod
    def join(owner, member, group):
        """Both sides agree -> [(who, the operation)]"""
        return [(owner, {"op": "invite", "group": "{%s}" % group, "who": "{%s}" % member}), (member, {"op": "accept", "node": "{%s}" % group})]

    # ---- What only a Brain of today has here

    def agent(self, who, method, params):
        """What an agent asks over MCP -> (status, answer)"""
        status, answer = ask("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, self.key_of.get(who), headers=MCP)
        answer = answer.get("result", answer) if isinstance(answer, dict) else answer
        return status, answer.get("structuredContent", answer) if isinstance(answer, dict) else answer

    def installs(self):
        """[(when, (status, answer))]: a Package put in, nothing changed, one field more. What is in force after each."""
        yield "the first install", self.install(PROBE)
        yield "nothing changed", self.install(PROBE)
        with tempfile.TemporaryDirectory() as folder:
            changed = shutil.copytree(PROBE, folder + "/probe") + "/package.py"
            with open(PROBE + "/package.py") as f:
                text = f.read().replace('"1.0.0"', '"1.1.0"').replace("    # one field more\n", "    owner = Field(max=80)\n")
            with open(changed, "w") as f:
                f.write(text)
            yield "one changed", self.install(folder + "/probe")

    def install(self, folder):
        with tempfile.NamedTemporaryFile("w") as key:
            key.write(self.key_of["keeper"])
            key.flush()
            done = subprocess.run(["python", "-B", "-m", "installer.pkg", "install", folder, "--brain", os.environ["BRAIN_API"], "--token-file", key.name, "--only", CHANGES],
                                  cwd="/app", capture_output=True, text=True, timeout=300)
        if done.returncode:
            raise RuntimeError("the installer refused %s: %s" % (os.path.basename(folder), (done.stdout + done.stderr)[-2000:]))
        status, answer = self.ask("keeper", "POST", "/v1/install", {"in_force": ["Probe"], "group": "all"})
        return status, {name: {what: one[what] for what in ("version", "group", "gone")} for name, one in answer.get("in_force", {}).items()}


def doors():
    """Every address of the main host -> [(method, path)]"""
    with open("/app/shared/contracts/api/addresses.json") as f:
        return [(method, line["path"]) for line in json.load(f)["addresses"] if line["site"] == "main" and not line.get("inside")
                for method in line["methods"] if (method, line["path"]) != ("GET", "/mcp")]                 # that one stays open

