"""How does a Brain made from a tree stand here for an hour?   A PostgreSQL, and beside it the image of that tree.

    with Server() as server:
        one = Brain(server, tree)
        one.run("measured.crowd", "1000")         a module of this folder, run beside it

All of it runs in containers that share one network without a way out. So no Automation in it reaches anybody, and nobody reaches it. What asks
it runs there too. All of it is called brain-trial-<what>-<mark> and something behind it, as shared/deploy/proofs/boxes says. Everything is taken away
at the end, and after HOURS in any case. It needs Docker, and nothing else of this machine."""
import contextlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BOXES = os.path.join(HERE, "..", "deploy", "proofs", "boxes")
HOURS = 6                       # then its boxes go, whatever became of this program
SECONDS_TO_START = 120          # a Brain that does not answer by then did not start
with open(os.path.join(HERE, "..", "deploy", "compose", "images.env")) as images:
    POSTGRES = next(line.split("=", 1)[1].strip() for line in images if line.startswith("POSTGRES_IMAGE="))
KEEPER = "keeper@example.test"
API = "http://127.0.0.1:8080"


class CouldNotStart(Exception):
    """What it was that did not start, and the last it said."""


class Server:
    """PostgreSQL and the network. `settings`: its own, as "name=value". `what`: what is tried on it, for the name."""

    def __init__(self, settings=(), what="load"):
        self.settings, self.name, self.guard = settings, boxes("new", what), None
        self.folder = tempfile.mkdtemp(prefix=self.name + "-")

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_): self.close()

    def start(self):
        password = os.path.join(self.folder, "password")        # the folder is ours alone, and nobody else opens it
        with open(password, "w") as f:
            f.write(secrets.token_hex(32))
        self.guard = int(boxes("clear-in", str(HOURS * 3600), self.name))
        docker("run", "-d", "--name", self.name, "--network", "none", "--shm-size", "1g", "-v", password + ":/password:ro",
               "-v", self.name + "-data:/var/lib/postgresql/data", "-e", "POSTGRES_PASSWORD_FILE=/password", "-e", "POSTGRES_DB=brain", POSTGRES, *[part for one in self.settings for part in ("-c", one)])
        # over TCP: while it is being made, the server answers on its socket alone
        self.until("PostgreSQL", self.name, lambda: works("docker", "exec", self.name, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "postgres", "-d", "brain"))

    def owner(self, database):
        with open(os.path.join(self.folder, "password")) as f:
            return "host=127.0.0.1 dbname=%s user=postgres password=%s" % (database, f.read())

    def new_database(self, name): docker("exec", self.name, "createdb", "-U", "postgres", name)

    def another(self, what):
        """A name for one more box of this run."""
        return "%s-%s-%s" % (self.name, what, secrets.token_hex(4))

    def image(self, tree, dockerfile):
        """The image of this tree, made the way a release is."""
        name = self.another("image")
        docker("build", "-q", "-f", os.path.join(tree, dockerfile), "--build-arg", "BRAIN_BUILD=load", "-t", name, tree)
        return name

    def run(self, image, *command, settings=None, given=""):
        """Runs a command of this image beside the database, and gives what it printed."""
        done = subprocess.run(["docker", "run", "--rm", "-i", *self.beside(settings, self.another("run")), "--entrypoint", command[0], image, *command[1:]],
                              input=given, stdout=subprocess.PIPE, text=True, timeout=HOURS * 3600)
        if done.returncode:
            raise CouldNotStart("%s ended with %d: %s" % (" ".join(command)[:200], done.returncode, done.stdout[-2000:]))
        return done.stdout

    def serve(self, image, settings):
        """The same, but it goes on running, and it answers when this ends -> its name"""
        name = self.another("api")
        docker("run", "-d", *self.beside(settings, name), image, "api")
        self.until("the API", name, lambda: works("docker", "exec", name, "python", "-B", "-c", "import urllib.request; urllib.request.urlopen('%s/readyz', timeout=5)" % API))
        return name

    def beside(self, settings, name):
        """What `docker run` is told of a container beside the database. Settings go by a file: what stands on a command line, every user of the machine can read."""
        handle, path = tempfile.mkstemp(prefix="settings-", dir=self.folder)
        with open(handle, "w") as f:
            f.writelines("%s=%s\n" % one for one in (settings or {}).items())
        return ["--name", name, "--network", "container:" + self.name, "--user", "%d:%d" % (os.getuid(), os.getgid()), "--ulimit", "nofile=65536:65536", "--env-file", path,
                "-e", "PYTHONPATH=/app:/load", "-e", "PYTHONDONTWRITEBYTECODE=1", "-v", self.folder + ":/kept", "-v", HERE + ":/load:ro"]

    def until(self, what, container, ready):
        late = time.monotonic() + SECONDS_TO_START
        while not ready():
            if time.monotonic() > late:
                said = subprocess.run(["docker", "logs", "--tail", "20", container], capture_output=True, text=True)
                raise CouldNotStart("%s did not start: %s" % (what, (said.stdout + said.stderr)[-2000:]))
            time.sleep(0.5)

    def close(self):
        """What was measured is not lost when something cannot be taken away: that is said, and the guard tries again later."""
        try:
            boxes("clear", self.name)
            if self.guard:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.guard, signal.SIGTERM)
        except (CouldNotStart, OSError, subprocess.TimeoutExpired) as why:
            print("not everything of %s is taken away: %s" % (self.name, why), file=sys.stderr)
        finally:
            shutil.rmtree(self.folder, ignore_errors=True)


class Brain:
    """A new, empty one. `tree` is the folder `brain` of a checkout. Only one at a time answers on a server: the ports of the API are fixed."""

    def __init__(self, server, tree, make=True):
        self.server, self.tree = server, os.path.realpath(tree)
        if not os.path.exists(os.path.join(self.tree, "shared", "deploy", "images", "Dockerfile")):
            raise CouldNotStart("%s is not the folder `brain` of a checkout" % tree)
        self.image = server.image(self.tree, "shared/deploy/images/Dockerfile")
        self.keys()
        if make:
            server.run(self.image, "/app/shared/deploy/run/start", "database", settings=self.of_owner)
            self.serve()

    def keys(self):
        """Its keys, made as for every new Brain, and the settings that name them."""
        at = "/kept/keys-brain"
        self.server.run(self.image, "/app/shared/deploy/run/new-keys", "--into", at, given=self.server.owner("brain") + "\n")

        def line(name):
            with open(os.path.join(self.server.folder, "keys-brain", name)) as f:
                return f.read()
        app, verify, owner = line("brain/app.dsn"), line("brain/verify.dsn"), line("brain-admin/owner.dsn")
        self.of_owner = {"MIGRATE_DSN": owner, "BRAIN_DSN": app, "VERIFY_DSN": verify, "FIRST_KEEPER_EMAIL": KEEPER, "BRAIN_API": API,
                         "BRAIN_MACHINE_KEY": at + "/brain-admin/machine.key"}
        self.of_api = {"BRAIN_DSN": app,
                       "PANEL_ORIGIN": "https://brain.example.test", "BRAIN_LISTEN_ON": "127.0.0.1", "BRAIN_ENCRYPTING_KEY": at + "/brain/encrypting.key",
                       "BRAIN_SIGNING_KEY": at + "/brain/signing.key", "BRAIN_MACHINE_PUBKEY": at + "/brain/machine.pub"}

    def serve(self): self.api = self.server.serve(self.image, settings=self.of_api)

    def stop(self): docker("stop", "-t", "20", self.api)

    def run(self, module, *arguments, given=None):
        """Runs a module of this folder beside it, with the owner's settings -> what it says, which is JSON."""
        return json.loads(self.server.run(self.image, "python", "-B", "-m", module, *arguments, settings=self.of_owner, given=json.dumps(given)))

    def commit(self):
        """Which commit the tree is at, with a + when something in it is not committed."""
        git = ["git", "-C", self.tree]
        at = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        return at + ("+" if subprocess.run([*git, "status", "--porcelain", "."], capture_output=True, text=True).stdout else "")


def docker(*arguments):
    done = subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=1800)
    if done.returncode:
        raise CouldNotStart("docker %s: %s" % (arguments[0], done.stderr[-2000:]))
    return done.stdout.strip()


def boxes(*asked):
    """The names of the boxes, and their end, stand in one place for every trial."""
    done = subprocess.run([BOXES, *asked], capture_output=True, text=True, timeout=300)
    if done.returncode:
        raise CouldNotStart("boxes %s: %s" % (asked[0], done.stderr[-2000:]))
    return done.stdout.strip()


def works(*command): return subprocess.run(command, capture_output=True, timeout=30).returncode == 0
