"""Tools offered by what a session has open (on, when, needs_change, opens), over HTTP JSON-RPC at /mcp.

  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_SEED=results/seed.json \\
    [BRAIN_RESTART_CMD="<restarts brain-api on BRAIN_API>"] [BRAIN_API_REPLICA=http://127.0.0.1:18650] \\
    .venv/bin/python core/tests/api/mcp/test_mcp_open.py

Needs a seeded stand (core/api/stand-up.sh seed). Each run writes the fixture shared/stand/fixtures/dev-stand/tools-open.json as the operator and shows
it only to two fresh people: Ana, who makes the nodes and may change them, and Cy, who may only see them. One block per
acceptance item of the dynamic tool list (phase 1). Block 8 runs only with BRAIN_RESTART_CMD or BRAIN_API_REPLICA; without
them it says so and does not count as a pass of that item.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import http.client, json, os, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request, uuid
ROOT = BRAIN

C = client.Checks()
SEED = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))
FIXTURE = json.load(open(os.path.join(ROOT, "shared", "stand", "fixtures", "dev-stand", "tools-open.json")))
FIXTURE_TOOLS = {tool["name"] for tool in FIXTURE["tools"]}
SEES = {step: set(names) for step, names in FIXTURE["sees"].items()}

operator = client.token(SEED["operator"])
people = {name: str(uuid.uuid4()) for name in ("Ana", "Cy")}
tokens = {name: client.token(person) for name, person in people.items()}
for name, person in people.items():
    client.call("POST", "/v1/node", {"id": person, "body": {"kind": "Person", "name": name + " (open test)"}}, tok=tokens[name])


# ── JSON-RPC with the session header ───────────────────────────────────────────────────────────────────────────────────

def rpc(method, params=None, tok=None, session=None, api=None):
    """One JSON-RPC request. -> (status, body, the Mcp-Session-Id header of the answer)."""
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + tok}
    if session:
        headers["Mcp-Session-Id"] = session
    message = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": method, "params": params or {}}
    request = urllib.request.Request((api or client.API) + "/mcp", data=json.dumps(message).encode(), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, json.loads(answer.read() or b"null"), answer.headers.get("Mcp-Session-Id")
    except urllib.error.HTTPError as refusal:
        return refusal.code, json.loads(refusal.read() or b"null"), None


def start_session(tok, api=None):
    status, body, session = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                               "clientInfo": {"name": "open-test", "version": "0"}}, tok, api=api)
    return session


def listed(tok, session, api=None):
    """The fixture's tools this session lists now (the generic ones and other setups' are left out)."""
    status, body, _ = rpc("tools/list", tok=tok, session=session, api=api)
    return {tool["name"] for tool in body["result"]["tools"]} & FIXTURE_TOOLS


def use(name, arguments, tok, session, api=None):
    """Call a tool. -> (refused, structured answer)."""
    status, body, _ = rpc("tools/call", {"name": name, "arguments": arguments}, tok, session, api=api)
    if "result" not in body:
        return True, {"status": status, "body": body}
    return body["result"]["isError"], body["result"]["structuredContent"]


class Stream:
    """A held GET /mcp stream for one session; counts the notifications/tools/list_changed it is sent."""

    def __init__(self, tok, session):
        self.heard = 0
        self.lock = threading.Lock()
        address = urllib.parse.urlparse(client.API)
        self.connection = http.client.HTTPConnection(address.hostname, address.port, timeout=60)
        self.connection.request("GET", "/mcp", headers={"Accept": "text/event-stream", "Authorization": "Bearer " + tok,
                                                         "Mcp-Session-Id": session})
        self.answer = self.connection.getresponse()
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        try:
            for line in self.answer:
                if b"notifications/tools/list_changed" in line:
                    with self.lock:
                        self.heard += 1
        except Exception:
            pass

    def heard_more_than(self, before, seconds=5.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            with self.lock:
                if self.heard > before:
                    return True
            time.sleep(0.05)
        return False

    def close(self):
        self.connection.close()


def node(tok, body):
    status, made = client.call("POST", "/v1/node", {"body": body}, tok=tok)
    return made["id"]


def rev_of(tok, node_id):
    return client.call("GET", "/v1/node/" + node_id, tok=tok)[1]["rev"]


def state_of(tok, node_id):
    return json.loads(client.call("GET", "/v1/node/" + node_id, tok=tok)[1]["body"])["state"]


def facts_of(tok, node_id):
    return client.call("GET", "/v1/node/" + node_id + "?include=facts", tok=tok)[1].get("facts") or []


# ── The fixture: the operator writes the setup and its tools, Ana and Cy may see them ─────────────────────────────────────

ops = [{"op": "node", "as": "$setup", "body": FIXTURE["setup"]}]
for number, tool in enumerate(FIXTURE["tools"]):
    ops.append({"op": "node", "as": "$t%d" % number, "body": tool})
    ops.append({"op": "link", "src": "$t%d" % number, "dst": "$setup", "kind": "in"})
for person in people.values():
    ops.append({"op": "link", "src": person, "dst": "$setup", "kind": "see"})
    for number in range(len(FIXTURE["tools"])):
        ops.append({"op": "link", "src": person, "dst": "$t%d" % number, "kind": "see"})
status, written = client.call("POST", "/v1/batch", {"ops": ops}, tok=operator)
C.add("the operator writes the fixture's setup and its %d tools" % len(FIXTURE["tools"]), status == 200, written)

policy = node(tokens["Ana"], FIXTURE["nodes"]["policy"])
meeting = node(tokens["Ana"], FIXTURE["nodes"]["meeting"])
client.call("POST", "/v1/link", {"src": people["Cy"], "dst": policy, "kind": "see"}, tok=tokens["Ana"])


# ── 1. A fresh session lists the tools without `on`, and none with `on` ────────────────────────────────────────────────

ana = start_session(tokens["Ana"])
C.add("1. initialize hands out a session id (Mcp-Session-Id)", bool(ana), ana)
C.add("1. a fresh session lists the setup's tools without on, and none with on", listed(tokens["Ana"], ana) == SEES["nothing_open"],
      sorted(listed(tokens["Ana"], ana)))
C.add("1. a client with no session id lists the same (nothing is open for it)", listed(tokens["Ana"], None) == SEES["nothing_open"])


# ── 2. Opening a proposed Policy sends list_changed and adds its tools; nothing for a Meeting ──────────────────────────

stream = Stream(tokens["Ana"], ana)
time.sleep(0.3)
before = stream.heard
refused, opened = use("open", {"node": policy}, tokens["Ana"], ana)
C.add("2. open on the proposed policy answers the node and names it opened", not refused and opened.get("now_open") == policy, opened)
C.add("2. ...and the session's stream is sent list_changed", stream.heard_more_than(before))
C.add("2. the list adds about_policy, add_fact_here, add_rule and rule (and note_on_anything, on any node)",
      listed(tokens["Ana"], ana) == SEES["proposed_policy_changer"], sorted(listed(tokens["Ana"], ana)))
C.add("2. ...and nothing for a meeting", "summarise" not in listed(tokens["Ana"], ana))
refused, answer = use("add_fact_here", {"what": "asked in the weekly", "source": "chat"}, tokens["Ana"], ana)
C.add("2. {\"$open\": \"id\"} resolves from the stored open node: the fact lands on the policy",
      not refused and any((f.get("body") or {}).get("what") == "asked in the weekly" for f in facts_of(tokens["Ana"], policy)), answer)


# ── 3. rule moves the policy to ruled, sends list_changed, and the list moves with it ──────────────────────────────────

rev_before = rev_of(tokens["Ana"], policy)
before = stream.heard
refused, answer = use("rule", {}, tokens["Ana"], ana)
C.add("3. rule moves the policy to ruled, at the open node's rev ({\"$open\": \"rev\"})",
      not refused and state_of(tokens["Ana"], policy) == "ruled" and rev_of(tokens["Ana"], policy) == rev_before + 1, answer)
C.add("3. ...and the session's stream is sent list_changed", stream.heard_more_than(before))
C.add("3. the list drops add_rule and rule, and adds suspend and retire", listed(tokens["Ana"], ana) == SEES["ruled_policy_changer"],
      sorted(listed(tokens["Ana"], ana)))

before = stream.heard
use("open", {"node": meeting}, tokens["Ana"], ana)
C.add("2. opening a meeting sends list_changed again", stream.heard_more_than(before))
C.add("2. a meeting lists summarise and note_on_anything, and no policy tool", listed(tokens["Ana"], ana) == SEES["meeting_changer"],
      sorted(listed(tokens["Ana"], ana)))
stream.close()


# ── on: "Node" is offered whatever is open; a when on record.facts.<kind>.<field> reads the newest fact ────────────────────

C.add("Node: note_on_anything is offered on a meeting and on a policy alike",
      "note_on_anything" in listed(tokens["Ana"], ana) and "note_on_anything" in SEES["proposed_policy_changer"])
C.add("facts: rebuild is not offered while the node has no substrate fact", "rebuild" not in listed(tokens["Ana"], ana))
client.call("POST", "/v1/fact", {"node": meeting, "body": {"kind": "substrate", "stage": "substrate"}, "source": "open-test"}, tok=tokens["Ana"])
C.add("facts: rebuild is offered once the newest substrate fact says stage substrate", "rebuild" in listed(tokens["Ana"], ana))
client.call("POST", "/v1/fact", {"node": meeting, "body": {"kind": "substrate", "stage": "built"}, "source": "open-test"}, tok=tokens["Ana"])
C.add("facts: ...and not once a newer substrate fact says another stage (the newest decides)", "rebuild" not in listed(tokens["Ana"], ana))
refused, answer = use("rebuild", {}, tokens["Ana"], ana)
C.add("facts: calling rebuild now is refused 409, failed when", refused and answer.get("status") == 409 and answer.get("failed") == "when", answer)
client.call("POST", "/v1/fact", {"node": meeting, "body": {"kind": "substrate", "stage": "substrate"}, "source": "open-test"}, tok=tokens["Ana"])
newer = [{"op": "fact", "node": meeting, "body": {"kind": "note", "n": n}, "source": "open-test"} for n in range(250)]
status, answer = client.call("POST", "/v1/batch", {"ops": newer}, tok=tokens["Ana"])
C.add("facts: the newest substrate fact decides however many newer facts of other kinds the node has (250 here)",
      status == 200 and "rebuild" in listed(tokens["Ana"], ana), (status, str(answer)[:200]))


# ── 4. A caller who may see but not change gets no needs_change tool, and calling one is refused 409 ─────────────────────

second_policy = node(tokens["Ana"], FIXTURE["nodes"]["policy"])
client.call("POST", "/v1/link", {"src": people["Cy"], "dst": second_policy, "kind": "see"}, tok=tokens["Ana"])
cy = start_session(tokens["Cy"])
use("open", {"node": second_policy}, tokens["Cy"], cy)
C.add("4. Cy, who may only see the policy, lists about_policy and no tool that needs change",
      listed(tokens["Cy"], cy) == SEES["proposed_policy_reader"], sorted(listed(tokens["Cy"], cy)))
refused, answer = use("rule", {}, tokens["Cy"], cy)
C.add("4. Cy calling rule by name: 409 not offered now, failed needs_change",
      refused and answer.get("status") == 409 and answer.get("error") == "not offered now" and answer.get("failed") == "needs_change", answer)
C.add("4. ...and the policy is still proposed", state_of(tokens["Ana"], second_policy) == "proposed")
refused, answer = use("about_policy", {}, tokens["Cy"], start_session(tokens["Cy"]))
C.add("4. a tool for an open policy, called with nothing open: 409, failed on",
      refused and answer.get("status") == 409 and answer.get("failed") == "on", answer)


# ── 5. when is checked again when the tool runs: a state moved since the list refuses the call, nothing written ───────────

first, second = start_session(tokens["Ana"]), start_session(tokens["Ana"])
use("open", {"node": second_policy}, tokens["Ana"], first)
use("open", {"node": second_policy}, tokens["Ana"], second)
C.add("5. the first session lists rule on the proposed policy", "rule" in listed(tokens["Ana"], first))
refused, answer = use("rule", {}, tokens["Ana"], second)
C.add("5. the second session rules it", not refused and state_of(tokens["Ana"], second_policy) == "ruled", answer)
rev_now, facts_now = rev_of(tokens["Ana"], second_policy), len(facts_of(tokens["Ana"], second_policy))
refused, answer = use("rule", {}, tokens["Ana"], first)
C.add("5. the first session's rule is then refused 409, failed when", refused and answer.get("status") == 409 and answer.get("failed") == "when", answer)
refused, answer = use("add_rule", {"rule": "too late"}, tokens["Ana"], first)
C.add("5. ...so is its add_rule", refused and answer.get("status") == 409, answer)
C.add("5. ...and nothing was written: the policy keeps its rev and its facts",
      rev_of(tokens["Ana"], second_policy) == rev_now and len(facts_of(tokens["Ana"], second_policy)) == facts_now)


# ── 6. A tool that could never run is refused when it is written ─────────────────────────────────────────────────────────

for bad in FIXTURE["refused_when_written"]:
    tool = {"kind": "Tool", "name": "never_" + uuid.uuid4().hex[:8],
            "input_schema": {"type": "object", "properties": {"node": {"type": "string"}}}}
    tool.update({key: value for key, value in bad.items() if key != "why"})     # a case may name the tool itself
    status, answer = client.call("POST", "/v1/node", {"body": tool}, tok=tokens["Ana"])
    C.add("6. refused when written: %s (400)" % bad["why"], status == 400, (status, answer))
status, ok_tool = client.call("POST", "/v1/node", {"body": FIXTURE["tools"][6]}, tok=tokens["Ana"])
C.add("6. a well-formed tool is written as before", status == 201, ok_tool)
status, answer = client.call("PUT", "/v1/node/" + ok_tool["id"], {"body": dict(FIXTURE["tools"][6], calls=[
    {"op": "get", "id": {"$open": "id"}}, {"op": "fact", "node": {"$open": "id"}, "body": {"kind": "x"}, "source": "x"}]),
    "rev": ok_tool["rev"]}, tok=tokens["Ana"])
C.add("6. ...and an edit that would make it mix reads and writes is refused (400)", status == 400, (status, answer))
status, answer = client.call("POST", "/v1/batch", {"ops": [{"op": "edit", "id": ok_tool["id"], "rev": ok_tool["rev"], "set": {"calls": [
    {"op": "edit", "id": {"$in": "node"}, "rev": 1, "set": {}}]}}]}, tok=tokens["Ana"])
C.add("6. ...so is a set of only its calls that edits another node than the open one (400)", status == 400, (status, answer))
plain = {"kind": "Tool", "name": "plain_" + uuid.uuid4().hex[:8], "input_schema": {"type": "object", "properties": {
    "node": {"type": "string"}, "rev": {"type": "integer"}}}, "calls": [
    {"op": "edit", "id": {"$in": "node"}, "rev": {"$in": "rev"}, "set": {"note": "x"}}]}
status, answer = client.call("POST", "/v1/node", {"body": plain}, tok=tokens["Ana"])
C.add("6. a tool with no on that edits a node its input names is written as before (201)", status == 201, (status, answer))
plain_tool = answer
status, answer = client.call("PUT", "/v1/node/" + plain_tool["id"], {"body": dict(plain, description="same tool, written again"),
                                                              "rev": plain_tool["rev"]}, tok=tokens["Ana"])
C.add("6. ...and written again (same node, same name) it still passes (200)", status == 200, (status, answer))
status, answer = client.call("PUT", "/v1/node/" + plain_tool["id"], {"body": dict(plain, name="whoami"), "rev": plain_tool["rev"] + 1},
                      tok=tokens["Ana"])
C.add("6. ...but renamed to a generic call's name it is refused (400)", status == 400, (status, answer))


# ── 7. A read tool answers what REST answers, for the same caller; hidden answers like missing ────────────────────────────

reader = start_session(tokens["Ana"])
refused, answer = use("open", {"node": policy}, tokens["Ana"], reader)
status, rest = client.call("GET", "/v1/node/" + policy, tok=tokens["Ana"])
C.add("7. open (a get) answers exactly GET /v1/node/<id>", not refused and answer["results"][0] == rest, (answer, rest))
refused, answer = use("find_words", {"words": "packages"}, tokens["Ana"], reader)
status, rest = client.call("GET", "/v1/search?q=packages", tok=tokens["Ana"])
searched = dict(answer["results"][0]) if not refused else {}
sealed = ("cursor" in searched) == ("cursor" in rest)          # a cursor is sealed afresh on every read (a new IV), so its bytes differ
searched.pop("cursor", None)
rest.pop("cursor", None)
C.add("7. find_words (a search) answers exactly GET /v1/search (its sealed cursor aside)", sealed and searched == rest, (answer, rest))
hidden = node(tokens["Ana"], {"kind": "Document", "title": "Ana's alone"})
refused, hidden_answer = use("open", {"node": hidden}, tokens["Cy"], start_session(tokens["Cy"]))
refused_missing, missing_answer = use("open", {"node": str(uuid.uuid4())}, tokens["Cy"], start_session(tokens["Cy"]))
status, rest = client.call("GET", "/v1/node/" + hidden, tok=tokens["Cy"])
C.add("7. a node Cy may not see answers 404, the body REST answers",
      refused and hidden_answer.pop("status") == 404 and hidden_answer == rest, (hidden_answer, rest))
C.add("7. ...the same answer as a missing node", refused_missing and missing_answer.get("error") == rest.get("error"), missing_answer)
refused, answer = use("find_words", {"words": "x", "request_id": "read-twice-1234"}, tokens["Ana"], reader)
C.add("7. a read tool has no request_id (400)", refused and answer.get("status") == 400, answer)


# ── 8. A session outlives its process: a restart or another replica keeps the open node and the list ──────────────────────

kept = start_session(tokens["Ana"])
use("open", {"node": policy}, tokens["Ana"], kept)
expected = listed(tokens["Ana"], kept)
if os.environ.get("BRAIN_API_REPLICA"):
    replica = os.environ["BRAIN_API_REPLICA"]
    C.add("8. another replica lists the same tools for the session", listed(tokens["Ana"], kept, api=replica) == expected,
          sorted(listed(tokens["Ana"], kept, api=replica)))
    refused, answer = use("add_fact_here", {"what": "from the replica", "source": "chat"}, tokens["Ana"], kept, api=replica)
    C.add("8. ...and its tools write to the open node there", not refused and answer["results"][0].get("node") in (policy, None), answer)
if os.environ.get("BRAIN_RESTART_CMD"):
    subprocess.run(os.environ["BRAIN_RESTART_CMD"], shell=True, check=True, capture_output=True)
    C.add("8. after a restart of brain-api the session still lists the same tools", listed(tokens["Ana"], kept) == expected,
          sorted(listed(tokens["Ana"], kept)))
if not os.environ.get("BRAIN_API_REPLICA") and not os.environ.get("BRAIN_RESTART_CMD"):
    print("note 8. not run: set BRAIN_API_REPLICA or BRAIN_RESTART_CMD", flush=True)


# ── 9. Another caller's session id is refused 404 ───────────────────────────────────────────────────────────────────────

status, body, _ = rpc("tools/list", tok=tokens["Cy"], session=ana)
C.add("9. Cy sending Ana's session id: 404", status == 404, (status, body))
status, body, _ = rpc("tools/list", tok=tokens["Cy"], session=str(uuid.uuid4()))
C.add("9. ...the same as a session id nobody has: 404", status == 404, (status, body))
status, body, _ = rpc("tools/list", tok=tokens["Ana"], session=ana)
C.add("9. Ana's own session id still answers", status == 200)

C.done("open tools")
