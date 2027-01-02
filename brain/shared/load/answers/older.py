"""How does a Brain of version 1.6 stand here, and how does it become one of today?   By its own image, and by the move as people do it.

It has `core/Dockerfile`. All that is known of how it starts stands here; its words stand in before.py. Both go when the move goes."""
import json
import os

from answers.world import PEOPLE
from brain import KEEPER, Brain, docker

DAY = "86400"
SIGN = ("python", "-B", "-m", "core.api.request.caller_tokens")


def is_older(tree): return os.path.exists(os.path.join(tree, "core", "Dockerfile"))


class Older:
    """An empty Brain of before, on this server."""

    def __init__(self, server, tree):
        self.server, self.image = server, server.image(os.path.realpath(tree), "core/Dockerfile")
        server.new_database("older")
        self.owner, at = server.owner("older"), "/kept/keys-older"
        os.mkdir(os.path.join(server.folder, "keys-older"))
        server.run(self.image, "shared/deploy/run/entry", "migrate", settings={"MIGRATE_DSN": self.owner, "FIRST_OPERATOR_EMAIL": KEEPER})
        server.run(self.image, *SIGN, "keygen", at)
        self.of_api = {"BRAIN_DSN": "host=127.0.0.1 dbname=older user=core_app", "BRAIN_PUBKEY": at + "/signer.pub"}
        keeper = self.sql("SELECT id FROM core_operator_id")
        self.people = dict(PEOPLE, keeper=keeper)
        self.keys = {name: server.run(self.image, *SIGN, "issue", at + "/signer.key", id, DAY).strip() for name, id in self.people.items()}
        self.serve()

    def serve(self): self.api = self.server.serve(self.image, settings=self.of_api)

    def sql(self, said): return docker("exec", self.server.name, "psql", "-X", "-U", "postgres", "-d", "older", "-Atc", said)

    def shut(self):
        """The move takes only from a Brain that nobody writes to: its API is stopped, and its door is closed."""
        docker("stop", "-t", "20", self.api)
        self.sql("REVOKE CONNECT ON DATABASE older FROM PUBLIC, core_app")

    def open_again(self):
        self.sql("GRANT CONNECT ON DATABASE older TO PUBLIC, core_app")
        self.serve()

    def run(self, image, module, *arguments, **given):
        """As Brain.run, by the image of today: it has what asks."""
        return json.loads(self.server.run(image, "python", "-B", "-m", module, *arguments, settings={"OLDER_DSN": self.owner},
                                          given=json.dumps(dict(given, people=self.people, keys=self.keys))))


def moved(server, older_tree, tree, tasks):
    """Fills one of before, moves it, and asks both -> the two recordings. The one of before is asked last: only one API at a time answers here."""
    older, new = Older(server, older_tree), Brain(server, tree, make=False)
    made = older.run(new.image, "answers.ask", "fill", tasks=tasks)
    older.shut()
    # what people wrote needs a rule from the founder; what is made up here goes along whole
    rules = os.path.join(server.folder, "rules")
    with open(rules, "w") as f:
        for name in ("rules", "tests/rules.trial"):
            with open(os.path.join(new.tree, "core", "move", name)) as said:
                f.write(said.read())
    server.run(new.image, "/app/shared/deploy/run/carry", settings=dict(new.of_owner, OLDER_DSN=older.owner, RULES="/kept/rules", OLDER_PEOPLE=KEEPER, OLDER_DOMAINS=KEEPER.partition("@")[2], OLDER_OPEN="0"))
    new.serve()
    after = new.run("answers.ask", "moved", given={"people": older.people, "made": made})
    new.stop()
    older.open_again()
    return older.run(new.image, "answers.ask", "moved", made=made), after
