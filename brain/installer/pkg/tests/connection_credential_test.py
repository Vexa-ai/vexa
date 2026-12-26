"""python3 installer/pkg/tests/connection_credential_test.py · a Connection carries `credential`, as broker.v1 accepts it.

broker.v1 lets a person's Connection name the store its OAuth grant is kept under (`credential`: a provider, and how a grant is
made). A package declares such a Connection like any other: the line goes into the body as written, the sealed schema and the two
rules of oauth2 the broker holds beyond it judge it, and it is filed where the broker reads the Connections it runs, seen by no one
else. What the broker refuses (a credential on a service Connection, beside key_header or sign_in, an oauth2 authorize parameter
named like a cookie or a session, an owner's call that is no plain GET) is refused at build. One provider is one Connection's: twice
in a package is refused at build, and one a Connection in force names under another name is refused at install.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from pkg.install import checks

SOURCES = from_disk(PACKAGES, SAMPLES)
TOOLS = "# ── Tools".encode()
CREDENTIAL = {"provider": "example_calendar"}
OAUTH2 = {"client": "google", "authorize": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
          "scopes": ["https://www.googleapis.com/auth/calendar.readonly"], "account": {"call": "me", "at": "id"}}
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def connection(auth="person", more="", credential=CREDENTIAL, name="Diary", connection_name="example-diary"):
    return ('''class %s(Connection):
    """An example calendar, read under the person's own OAuth grant."""
    name = "%s"
    host = "calendar.example.com"
    auth = "%s"
    credential = %r
    calls = {"events.list": {"method": "GET", "path": "/events", "money": False}, "me": {"method": "GET", "path": "/users/me", "money": False},
             "event": {"method": "GET", "path": "/events/{id}", "args": ["id"], "money": False},
             "mark": {"method": "POST", "path": "/marks", "money": False}}
    interval = 3600
%s

''' % (name, connection_name, auth, credential, more)).encode()


def with_lines(lines):
    def files(folder):
        found = SOURCES(folder)
        if folder != "feed":
            return found
        source = found["package.py"]
        assert TOOLS in source
        return dict(found, **{"package.py": source.replace(TOOLS, lines + TOOLS, 1)})
    return files


def refusal(lines):
    try:
        compile_package(with_lines(lines), "feed")
        return None
    except Refused as e:
        return str(e)


feed = compile_package(with_lines(connection()), "feed")
body = json.loads(feed["connections/example-diary.json"])
seed = json.loads(feed["connections/example-diary.json.seed.json"])
check("a person's Connection carries its credential into the body as written", body.get("credential") == CREDENTIAL, body)
check("it is filed where the broker reads the Connections it runs, seen by no one, changed by the operator's group",
      "@seed:operator:connections" in seed.get("in", []) and seed["see"] == [] and seed["change"] == ["@seed:operator:group"], seed)
plain = compile_package(SOURCES, "feed")
check("nothing else moves: every other part's seed is as it was",
      all(feed[p] == plain[p] for p in plain if p.endswith(".seed.json") and p != "release.json.seed.json"),
      [p for p in plain if p.endswith(".seed.json") and feed.get(p) != plain[p]])

for name, lines in (("on a service Connection", connection("service")),
                    ("beside key_header", connection(more='    key_header = "X-Key"')),
                    ("with no provider", connection().replace(b"'provider'", b"'store'"))):
    why = refusal(lines) or ""
    check("broker.v1 refuses a credential %s, at build" % name, "broker.v1 refuses this Connection" in why, why)

with_oauth2 = dict(CREDENTIAL, oauth2=OAUTH2)
feed = compile_package(with_lines(connection(credential=with_oauth2)), "feed")
check("an oauth2 block the broker takes builds, as written", json.loads(feed["connections/example-diary.json"])["credential"] == with_oauth2)
for name, oauth2 in (("an authorize parameter named like a session", dict(OAUTH2, params={"session_hint": "x"})),
                     ("an authorize parameter named like a cookie", dict(OAUTH2, params={"Cookie": "x"})),
                     ("an authorize parameter that sends a notice", dict(OAUTH2, params={"sendUpdates": "all"})),
                     ("an owner's call that is a POST", dict(OAUTH2, account={"call": "mark", "at": "id"})),
                     ("an owner's call with a {name} in its path", dict(OAUTH2, account={"call": "event", "at": "id"})),
                     ("an owner's call the Connection does not declare", dict(OAUTH2, account={"call": "nobody", "at": "id"}))):
    why = refusal(connection(credential=dict(CREDENTIAL, oauth2=oauth2))) or ""
    check("refused at build, as the broker refuses it: %s" % name, "credential/oauth2/" in why, why)

why = refusal(connection() + connection(name="Diary2", connection_name="example-diary-two")) or ""
check("one provider twice in a package is refused at build", "credential provider 'example_calendar' is Diary's already" in why, why)


class Held:
    """what the installer reads of a brain here: the Connections in force, and one package's release in force"""
    def __init__(self, bodies, releases=None):
        self.bodies, self.releases = bodies, releases or {}

    def every(self, kind, here=False):
        return self.bodies if kind == "Connection" else []

    def read(self, key, ended=False, here=False):
        return self.releases.get(key)


made = [("feed", feed)]
other = {"kind": "Connection", "name": "old-diary", "credential": {"provider": "example_calendar"}}
why = ""
try:
    checks.refuse_shared_provider(Held([other]), made)
except Refused as e:
    why = str(e)
check("a provider a Connection in force names under another name is refused at install",
      why == "Feed's Connection example-diary names the credential provider example_calendar, which the Connection old-diary in force names: "
             "the broker runs one Connection a provider; end one of the two packages first", why)
ours = Held([other], {"installed:feed": {"release": "Feed@1.0.0"}, "release:Feed@1.0.0": {"names": {"Connection": ["old-diary"]}}})
check("unless that Connection is the package's own, in the release this one replaces", checks.refuse_shared_provider(ours, made) is None)
check("the same Connection in force again is no clash", checks.refuse_shared_provider(Held([dict(other, name="example-diary")]), made) is None)

second = {"release.json": json.dumps({"package": "Planner"}),
          "connections/planner-diary.json": json.dumps({"kind": "Connection", "name": "planner-diary", "credential": CREDENTIAL})}
why = ""
try:
    checks.refuse_shared_provider(Held([]), made + [("planner", second)])
except Refused as e:
    why = str(e)
check("two packages of one request naming one provider under two Connection names are refused at install",
      why == "Feed's Connection example-diary and Planner's Connection planner-diary name the same credential provider example_calendar: "
             "the broker runs one Connection a provider; where both are in force already, end one of the two packages first", why)

sys.exit(1 if failures else 0)
