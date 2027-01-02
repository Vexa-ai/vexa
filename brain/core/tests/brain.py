"""A whole Brain for a test: a database of its own, keys of its own, the API as it really starts, and people who signed in.

    with brain.whole("a_day") as here:
        anna = here.sign_in("Anna")
        made = anna.ask("POST", "/v1/node", {"body": {"kind": "Note", "title": "What we agreed"}})

Nobody signs in at a real service here: the house, which is in no released Brain, is said to have proved who they are. All that comes after that is the code of
`core/api/signin` itself. So this file has the keys of the Brain it made, and opens no other one.

Where the server of the database is, PGHOST, PGPORT, PGUSER and PGPASSWORD say; `core/tests/run` sets them. It needs Linux, which has all of 127.0.0.0/8:
the ports of the API are fixed, so each copy gets an address of its own."""

import base64
import contextlib
import http.client
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, NamedTuple

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.api.nodes import settings as brain_settings
from core.api.request import outside
from core.api.request.forms import Caller
from core.api.server import start, wire
from core.api.signin import login
from core.api.signin.forms import Proved
from shared import postgres

ROOT = Path(__file__).resolve().parents[2]                  # the folder brain
KEEPER = "Dana"                                             # who keeps «all» here; her address is the first the Brain waits for
SECONDS_TO_START, SECONDS_TO_ANSWER, SECONDS_TO_STOP = 60, 60, 40
EDGE = {"CF-Connecting-IP": "192.0.2.7"}                    # what comes with a request that came through edge
ORIGINS = {"PANEL_ORIGIN": "https://brain.example", "CONFIRM_ORIGIN": "https://confirm.example", "BRAIN_PAGES_HOST": "rooms.pages.example"}
ORIGIN_OF = {"main": ORIGINS["PANEL_ORIGIN"], "confirm": ORIGINS["CONFIRM_ORIGIN"]}
HOUSE = {"id": "house", "name": "The house", "issuers": ["https://house.example"], "auth_url": "https://house.example/auth",
         "token_url": "https://house.example/token", "client_id": "a-brain", "trusted": True}


class Answer(NamedTuple):
    status: int
    body: Any                   # as JSON when it is JSON, else the bytes
    headers: dict[str, str]     # by small names

    @property
    def why(self): return self.body.get("reason") if isinstance(self.body, dict) else None


class Person(NamedTuple):
    """Somebody at a browser. Nobody is one without a cookie."""
    brain: "Brain"
    name: str
    account: str | None
    cookie: str | None

    def ask(self, method, path, body=None, copy=0, site="main", **headers) -> Answer:
        """Through edge, as people come. `copy`: which copy of the API answers."""
        said = {**EDGE, **{name.replace("_", "-"): value for name, value in headers.items()}}
        if self.cookie: said |= {"Cookie": self.cookie, "Origin": ORIGIN_OF.get(site, ORIGIN_OF["main"])}
        return self.brain.ask(method, path, body, said, copy, site)

    def write(self, *ops, copy=0, **more) -> Answer: return self.ask("POST", "/v1/batch", {"ops": list(ops), **more}, copy)

    def makes(self, copy=0, **body) -> str:
        """The id of the new Node."""
        made = self.write({"op": "make", "body": {"kind": "Note", **body}}, copy=copy)
        if made.status != 200: raise AssertionError("%s could not make a Node: %s" % (self.name, made))
        return made.body["results"][0]["id"]

    def reads(self, id, copy=0) -> Answer: return self.ask("GET", "/v1/node/" + id, copy=copy)


NTH = itertools.count(1)


class Brain:
    def __init__(self, database, folder):
        self.database, self.folder = database, Path(folder)
        self.nth = next(NTH)                # of this process: two that live at one time have no address in common
        self.owner = postgres.connect(dbname=database)      # past every wall: to look at the rows themselves
        self.environment = _environment(database, self.folder)
        self.copies: list = []              # (address, process), and None for one that was killed
        self.settings = start.settings_from(self.environment)
        self.keys = start.keys_from(self.settings)
        self.host = start.hosts_from(self.settings, self.keys)["main"]
        outside.use(outside.Outside(database=wire.Database(self.settings["dsn"], self.settings["dsn"], 4), clock=time.time, chance=os.urandom,
                                    settings=self.settings, keys=self.keys))

    # ---- people

    def sign_in(self, name) -> Person:
        """In a new browser. The first time they get an Account and a Group of their own, as anybody who comes."""
        proved = Proved("house", HOUSE["issuers"][0], name.lower(), address_of(name), True, None, name, None, True, int(time.time()), "signin", "/", {}, None)
        came = login.let_in(self.host, proved)
        return Person(self, name, came.login.account, came.cookies[0].partition(";")[0])

    @property
    def nobody(self) -> Person: return Person(self, "nobody", None, None)

    # ---- the API

    def begin(self, copies=1):
        for _ in range(copies): self.copies.append(self._start(len(self.copies)))

    def kill(self, copy):
        """As when the machine goes: nothing is put away first."""
        self.copies[copy][1].kill()
        self.copies[copy][1].wait(SECONDS_TO_STOP)

    def begin_again(self, copy): self.copies[copy] = self._start(copy)

    def ask(self, method, path, body=None, headers=None, copy=0, site="main") -> Answer:
        """From inside, unless the headers say that it came through edge."""
        content = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        connection = http.client.HTTPConnection(self.copies[copy][0], start.PORTS[site], timeout=SECONDS_TO_ANSWER)
        try:
            connection.request(method, path, content, headers or {})
            answer = connection.getresponse()
            content, said = answer.read(), {name.lower(): value for name, value in answer.getheaders()}
        finally: connection.close()
        return Answer(answer.status, json.loads(content) if content and said.get("content-type") == "application/json" else content, said)

    def _start(self, copy):
        address = "127.%d.%d.%d" % (16 * self.nth + copy, os.getpid() >> 8 & 255, os.getpid() % 254 + 1)
        log = self.folder / ("copy-%d.log" % copy)
        with log.open("a") as to:
            process = subprocess.Popen([sys.executable, "-B", "-m", "core.api.server.start"], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=to, stderr=to,
                                       env={**self.environment, "BRAIN_LISTEN_ON": address})
        until = time.monotonic() + SECONDS_TO_START
        while process.poll() is None and time.monotonic() < until:
            with contextlib.suppress(OSError):
                connection = http.client.HTTPConnection(address, start.PORTS["main"], timeout=5)
                connection.request("GET", "/readyz")
                if connection.getresponse().status == 200: return address, process
            time.sleep(0.1)
        process.kill()
        raise AssertionError("the API did not start: %s" % log.read_text()[-3000:])

    def end(self):
        for _, process in self.copies: process.terminate()
        for _, process in self.copies:
            try: process.wait(SECONDS_TO_STOP)
            except subprocess.TimeoutExpired: process.kill()
        self.owner.close()


@contextlib.contextmanager
def whole(name, copies=1):
    """A Brain with nothing in it, kept by KEEPER and open to everybody who signs in. The database is called so, and one of this name that is there goes."""
    database = "whole_" + name + os.environ.get("RUN_TAG", "")
    make(database)
    with tempfile.TemporaryDirectory(prefix="brain-") as folder:
        here = Brain(database, folder)
        try:
            keeper = here.sign_in(KEEPER)
            brain_settings.set_setting(Caller(keeper.account, "browser", fresh=True), "let_in", "everybody")
            here.begin(copies)
            yield here
        finally: here.end()


def empty(database):
    """A new database with nothing in it; one of this name that is there goes."""
    with postgres.connect(dbname="postgres") as server:
        server.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % postgres.name(database))
        server.execute("CREATE DATABASE %s" % postgres.name(database))


def make(database):
    """By the same program that makes every new Brain."""
    empty(database)
    made = subprocess.run([str(ROOT / "core/sql/create/create"), database], env={**os.environ, "FIRST_KEEPER_EMAIL": address_of(KEEPER)}, capture_output=True, text=True, timeout=120)
    if made.returncode: raise AssertionError("the database could not be made: %s" % (made.stderr or made.stdout)[-3000:])


def address_of(name): return "%s@example.test" % name.lower()


# ---- what the API is started with

def _environment(database, folder):
    services = folder / "services"
    services.mkdir()
    (services / "house.json").write_text(json.dumps(HOUSE))
    (services / "house.secret").write_text("made up for a test")
    signing, machine = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    (folder / "encrypting").write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
    (folder / "signing").write_bytes(signing.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (folder / "machine").write_bytes(machine.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))      # the API is not told of it
    (folder / "machine.pub").write_bytes(machine.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    # what says how to become the superuser, or belongs to another Brain on this machine, does not go along
    kept = {name: value for name, value in os.environ.items() if not name.startswith(("PG", "BRAIN_", "MIGRATE_", "VERIFY_"))}
    return {**kept, **ORIGINS, "BRAIN_DSN": _way_of_the_api(database), "BRAIN_LISTEN_ON": "127.0.0.1", "BRAIN_BUILD": "a test", "BRAIN_SIGNIN": str(services),
            "BRAIN_ENCRYPTING_KEY": str(folder / "encrypting"), "BRAIN_SIGNING_KEY": str(folder / "signing"), "BRAIN_MACHINE_PUBKEY": str(folder / "machine.pub")}


def _way_of_the_api(database):
    """The address of the database for the API, as its own user. The users belong to the whole server, and other tests run beside this one: so all of them give
    this user the same password, that of the server they were handed, and one at a time."""
    password = os.environ["PGPASSWORD"]
    with postgres.connect(dbname="postgres") as server, server.transaction():
        server.execute("SELECT pg_advisory_xact_lock(hashtext('the password of core_app'))")
        server.execute("ALTER ROLE core_app PASSWORD %s" % postgres.literal(password))
    return postgres.address_of({"host": os.environ["PGHOST"], "port": os.environ.get("PGPORT", "5432"), "user": "core_app", "password": password, "dbname": database})
