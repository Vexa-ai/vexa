"""The broker's id, as a package's grant to @broker is written: the one the brain names, never one the installer carries.
    python3 installer/pkg/tests/broker_id_test.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg import install, wire
from pkg.tests.fake import FakeBrain

bad = []


def check(what, holds, detail=""):
    print("%s %s" % ("ok  " if holds else "FAIL", what), "" if holds else detail)
    if not holds:
        bad.append(what)


def refused(call):
    try:
        call()
    except (install.Refused, wire.Refused) as error:
        return str(error)
    return None


OURS, THEIRS = "b0000000-0000-4000-8000-00000000000a", "b0000000-0000-4000-8000-00000000000b"
ASKED, ANSWER = [], {}


def http(method, url, headers=None, timeout=None, **rest):
    ASKED.append((method, url, headers["Authorization"]))
    return ANSWER["status"], {}, json.dumps(ANSWER["body"]).encode()


wire.http = http


def brain(value, status=200):
    """a live brain whose core answers this for the setting broker_identity"""
    ANSWER.update(status=status, body={"key": "broker_identity", "value": value, "default": None} if status == 200 else {"error": value})
    return wire.LiveBrain(wire.Mcp("https://brain.example", token="t"), caller="00000000-0000-4000-8000-000000000001")


SEED = {"key": "a", "see": ["@broker"]}
sight = lambda B: install.grant_ops(SEED, "record", B)

for name, broker in (("one installation", OURS), ("another", THEIRS)):
    check("%s: a grant to @broker names the broker that brain names, unchanged" % name,
          sight(brain(broker)) == [{"op": "link", "src": broker, "dst": "record", "kind": "see"}], sight(brain(broker)))
B = brain(OURS)
del ASKED[:]
sight(B), sight(B), B.client.fork().broker()
check("the brain is asked once, as the signed-in person, for the core setting",
      ASKED == [("GET", "https://brain.example/v1/setting?key=broker_identity", "Bearer t")], ASKED)

none = refused(lambda: sight(brain(None)))
check("a brain that names no broker: refused, saying what to set", none and "names no broker" in none and "broker.identity" in none, none)
no = refused(lambda: sight(brain("only the operator reads a core setting", 403)))
check("a caller who may not read it: refused with the brain's own words", no and "only the operator reads a core setting" in no, no)
person = [refused(lambda: sight(brain("sign in", status))) for status in (401, 403)]
check("whoever is not the operator is told whose token an install needs, and where that is written",
      all(p and "the operator's token" in p and "packages/README.md" in p for p in person), person)
odd = refused(lambda: sight(brain("not an id")))
check("an answer that is no id: refused", odd and "not an id" in odd, odd)
quiet = brain(None)
check("a package that names no broker never asks", install.grant_ops({"key": "a", "see": ["all"]}, "record", quiet) and quiet.log["queries"] == {}, quiet.log)

B = brain(OURS)
sight(B)
wire.kind_ids = wire.members_of = wire.groups_of = lambda *a: []
wire.thin_records = lambda client, ids: []
wire.in_parallel = lambda client, call, ids: []
same = wire.replay(wire.Mcp("https://brain.example", token="t"), B.log, B.caller)[1]
ANSWER["body"]["value"] = THEIRS
differ = wire.replay(wire.Mcp("https://brain.example", token="t"), B.log, B.caller)[1]
check("a kept plan is planned again when the brain names another broker, and not when it names the same", same == [] and len(differ) == 1, (same, differ))
check("the stand-in brain of the tests names one too", sight(FakeBrain())[0]["src"] == FakeBrain.broker_id)
print("broker id: %s" % ("PASS" if not bad else "%d wrong" % len(bad)))
sys.exit(1 if bad else 0)
