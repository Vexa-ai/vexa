"""The core's side of agent-jobs.v1 (shared/contracts/agent-jobs.v1), offline: no database, no agent.
  python3 core/tests/api/tools/test_agent_jobs_contract.py
  * the id and the submission of each accepted job are the ones the core makes from what the example says they were made from;
  * POST /v1/tool with attest runs the named tool with a submission the contract describes, and writes the example's own job; each
    refused example is 400 and writes nothing;
  * the inputs of each call pass or fail the core's own check of a tool's inputs as the example says;
  * a declared tool's answer has the shape the agent reads its revision from.
The declared tools here are stand-ins that take what the contract's calls carry: a package declares the real ones."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.records import batch
from core.api.records import erase
from core.api.records import keys
from core.api.records import nodes
from core.api.request import context
from core.api.request import errors as request_errors
from core.api.request import transaction
from core.api.server import handler
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.tools import call
from core.api.tools import declared_tools
from core.api.tools import input_keys
import time
from core.tests import client
from core.tests.api.stand_in import library
import glob, http.client, importlib.abc, importlib.machinery, io, json, os, sys, types
HERE = os.path.join(BRAIN, "core", "tests", "mcp")


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):   # as test_tool_door.py: server.py loads with no database driver
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")
from jsonschema import Draft202012Validator

C = client.Checks()
V1 = os.path.join(HERE, "..", "..", "..", "shared", "contracts", "agent-jobs.v1")
SCHEMA = json.load(open(os.path.join(V1, "agent-jobs.schema.json")))
GOLDEN = [json.load(open(g)) for g in sorted(glob.glob(os.path.join(V1, "golden", "*.json")))]
def named(part, verdict="accept"): return [g for g in GOLDEN if g["verdict"] == verdict and g["schema"].endswith("/" + part)]
def errors(part, value): return [e.message for e in Draft202012Validator(dict(SCHEMA, **{"$ref": "#/$defs/" + part})).iter_errors(value)]


JOBS = {g["title"]: g for g in named("job")}
WEB, CHAT, TASK = (JOBS[t] for t in ("a web update a person asked for", "a plain chat request", "a package's task sent to the agent"))
ME, KEYS = WEB["value"]["by"], WEB["with"]
keys.OPERATOR = KEYS["operator"]
calls.CFG = {"k_token": KEYS["key"].encode()}


# ── the id and the submission of each job ───────────────────────────────────────────────────────────────────────────────
def keyed(tool, *args): return keys.key_id(ME, input_keys.input_key_text(tool, {"args": list(args)}))
def signed(job, tool, args):
    at, proof = job["body"]["submission"].split("."); return nodes.session_submission(ME, tool, args, int(at)) == proof


for title, g in JOBS.items():
    job, b, tool = g["value"], g["value"]["body"], g["with"].get("tool")
    if b.get("intent") == "listen":
        C.add("%s: its id is the group's own key" % title,
              job["id"] == keys.space_key_id(keys.sid("meetings:group"), "vexa_follow:%s" % b["vexa_id"]), job["id"]); continue
    if b.get("intent") == "update":
        ident, args = keyed(tool, b["about"], b["request"]), {"about": b["about"], "prompt": b["how"], "request": b["request"]}
    elif b["kind"] == "ChatRequest":
        ident, args = keyed(tool, b["thread"], b["request"]), {k: b[k] for k in ("thread", "prompt", "request", "binding") if k in b}
    else:
        ident = keyed(g["with"]["creator"], b["about"])
        args = {"job": job["id"], "rev": job["rev"] - 1, "request": b["request"], "dispatch": b["dispatch"]}
    C.add("%s: its id is the person's own key over its inputs" % title, job["id"] == ident, (job["id"], ident))
    C.add("%s: its submission is the core's over the person, the tool and the inputs" % title, signed(job, tool, args), b["submission"])
    C.add("%s: another input is another submission" % title, not signed(job, tool, dict(args, request="other")))

# ── a signed-in page asks for a job ─────────────────────────────────────────────────────────────────────────────────────
TEXT = {"type": "string"}
def declared(name, inputs, body):     # a create with no key: the keyed one is test_keyed_create.py's
    return {"kind": "Tool", "name": name, "id": KEYS["tool"], "rev": 1, "vouched": False,
            "input_schema": {"type": "object", "additionalProperties": False, "required": inputs + ["submission"],
                             "properties": dict({k: TEXT for k in inputs}, submission=TEXT)},
            "calls": [{"op": "node", "body": dict(body, submission={"$in": "submission"})}]}


def given(*names): return {n: {"$in": n} for n in names}


TOOLS = {"request_web_update": declared("request_web_update", ["about", "prompt", "request"], dict(
             {k: WEB["value"]["body"][k] for k in ("kind", "role", "intent", "stage")}, how={"$in": "prompt"}, **given("about", "request"))),
         "request_chat": declared("request_chat", ["thread", "prompt", "request"],
                                  dict({"kind": "ChatRequest", "stage": "waiting"}, **given("thread", "prompt", "request"))),
         "edit_page": declared("edit_page", [], {"kind": "Page"})}
WRITTEN = []
declared_tools.declared = lambda me, coll=None: {n: (t, "cccccccc-cccc-4ccc-8ccc-cccccccccccc", False) for n, t in TOOLS.items()} if me == ME else {}
transaction.may_see = lambda me, node: True
erase.not_ended = lambda me: me


def write(me, ops, pre=None, post=None, rid=None, dry=False, sent=None, **_):
    WRITTEN.append((me, ops)); return [{"id": WEB["value"]["id"], "rev": 1}]


batch.write = write
context.AGENT.repress = frozenset()
context.SESSION_WORKERS = {ME: tuple(SCHEMA["$defs"]["attest"]["properties"]["name"]["enum"])}
fixed = types.SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
library("server", "time", fixed); fixed.time = lambda: float(WEB["value"]["body"]["submission"].split(".")[0])
SITE = "https://brain.example.org"
config.CFG = {"session_cookie": "brain-session", "origin": SITE, "k_session": b"k"}
session.session = lambda cfg, h: ME if session.cookies(h).get("brain-session") == "live" else None
sealed_values.unseal = lambda k, v: {"p": ME}


class Req(handler.H):
    """one request through H.route, as the server reads it, with no socket"""
    def __init__(s, body):
        raw = json.dumps(body).encode()
        s.path, s.command, s.rfile, s.close_connection = "/v1/tool", "POST", io.BytesIO(raw), False
        s.headers = http.client.HTTPMessage()
        for k, v in {"Cookie": "brain-session=live", "Origin": SITE, "Sec-Fetch-Site": "same-origin",
                     "Content-Type": "application/json", "Content-Length": str(len(raw))}.items(): s.headers[k] = v
        s.status = s.out = None
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()): s.status, s.out = status, obj


def door(body):
    WRITTEN.clear(); r = Req(body); r.route("POST"); return r.status, r.out


for g in named("attest"):
    st, out = door(g["value"])
    want = (WEB if g["value"]["name"] == "request_web_update" else CHAT)["value"]["body"]
    C.add("%s: the job written is the example's own, submission and all" % g["title"],
          st == 200 and len(WRITTEN) == 1 and WRITTEN[0][0] == ME and WRITTEN[0][1][0]["body"] == want, (st, out, WRITTEN))
    C.add("%s: its answer is the contract's" % g["title"], not errors("answer", out["structuredContent"]), out)
for g in named("attest", "refuse"):
    st, out = door(g["value"])
    C.add("%s: 400, nothing written" % g["title"], st == 400 and not WRITTEN, (st, out))

# ── the inputs of each call, by the core's own check ────────────────────────────────────────────────────────────────────
def resolved(p): return SCHEMA["$defs"][p["$ref"].rsplit("/", 1)[1]] if "$ref" in p else p
def inputs(part, key, name):
    for one in SCHEMA["$defs"][part]["oneOf"]:
        if one["properties"][key]["const"] == name:
            a = one["properties"]["arguments"]; return dict(a, properties={k: resolved(p) for k, p in a["properties"].items()})


for part, key in (("call", "name"), ("task_call", "field")):
    for verdict in ("accept", "refuse"):
        for g in named(part, verdict):
            try: call.check(inputs(part, key, g["value"][key]), g["value"]["arguments"]); said = "accept"
            except request_errors.Fail as e: said = "refuse" if e.status == 400 else e
            C.add("%s: %s" % (g["title"], verdict), said == verdict, said)

C.done("agent-jobs.v1, the core's side (offline)")
