"""python3 installer/pkg/tests/connection_credential_test.py · a Connection carries `credential`, as broker.v1 accepts it.

broker.v1 lets a person's Connection name the store its OAuth grant is kept under (`credential`: a provider, and how a grant is
made). A package declares such a Connection like any other: the line goes into the body as written, the sealed schema judges it,
and it is filed as a person's Connection is, so it gives nobody anything new. What broker.v1 refuses (a credential on a service
Connection, or beside key_header or sign_in) is refused at build.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused

SOURCES = from_disk(PACKAGES, SAMPLES)
TOOLS = "# ── Tools".encode()
CREDENTIAL = {"provider": "example_calendar"}
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def connection(auth="person", more=""):
    return ('''class Diary(Connection):
    """An example calendar, read under the person's own OAuth grant."""
    name = "example-diary"
    host = "calendar.example.com"
    auth = "%s"
    credential = %r
    calls = {"events.list": {"method": "GET", "path": "/events", "money": False}}
    interval = 3600
%s

''' % (auth, CREDENTIAL, more)).encode()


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
check("it is filed as a person's Connection: not where the broker reads its own, seen by no one, changed by the operator's group",
      "@seed:operator:connections" not in seed.get("in", []) and seed["see"] == [] and seed["change"] == ["@seed:operator:group"], seed)
plain = compile_package(SOURCES, "feed")
check("nothing else moves: every other part's seed is as it was",
      all(feed[p] == plain[p] for p in plain if p.endswith(".seed.json") and p != "release.json.seed.json"),
      [p for p in plain if p.endswith(".seed.json") and feed.get(p) != plain[p]])

for name, lines in (("on a service Connection", connection("service")),
                    ("beside key_header", connection(more='    key_header = "X-Key"')),
                    ("with no provider", connection().replace(b"'provider'", b"'store'"))):
    why = refusal(lines) or ""
    check("broker.v1 refuses a credential %s, at build" % name, "broker.v1 refuses this Connection" in why, why)

sys.exit(1 if failures else 0)
