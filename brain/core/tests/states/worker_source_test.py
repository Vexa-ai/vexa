"""worker_source_test.py · write_fact.source (14 Dec 2026): a fact step may set the written fact's source by copying one field of the
trigger record, only when the value is one of the fixed prefixes (automations.SOURCE_PREFIXES) then 3..200 of a bounded charset, the
whole value. Run for real in worker.py (Worker.run, step, fact_source, act) against an in-memory stand-in core: the positive case (the
copied source, by run_as), no source (automation:<id>, as before), and every refusal, each writing nothing: another prefix (the worker's
own broker: and automation: included), an over-long or too short value, a character outside the set, a trailing newline, a non-string,
an absent field, a template or literal source and a deeper or other-root path (the checker; and the run, should one get past it), a
schedule (no trigger record).

  python3 core/tests/states/worker_source_test.py"""
import copy, itertools, json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


class Store:
    """nodes and their facts; a fact op records its source and the caller as by"""
    def __init__(s): s.n = {}; s.fid = itertools.count(1)
    def add(s, nid, body, by=OP): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": []}
    def get_node(s, caller, nid, q=None):
        if nid not in s.n: raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["can_change"] = True; x["links"] = []; x["facts"] = list(reversed(x["facts"])); return x
    def write(s, caller, ops, pre=None, post=None):
        out = []
        for o in ops:
            assert o["op"] == "fact", o
            f = next(s.fid); s.n[o["node"]]["facts"].append({"id": f, "body": o["body"], "source": o["source"], "by": caller}); out.append({"node": o["node"], "id": f})
        return out


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP,
                          AGENT=types.SimpleNamespace(v=None), kind_of=lambda k: k)
import worker as W
import automations as A
import limits as LM
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))
W.S = S
seedkeys.OPERATOR = OP
w = W.Worker(OP)
w.wid = seedkeys.key_id(OP, "core:worker")
ASK, CARD, AID = u(1), u(2), u(4)
st.add(CARD, {"kind": "Card"})
N = itertools.count(100)
GOOD = "review:security/fact-source-prefix#0123abcd"


def auto(step, trigger=None):
    return {"kind": "Automation", "name": "t", "run_as": ME, "scope": u(9), "trigger": trigger or {"on": "create", "kind": "Ask"}, "steps": [step]}


def run(source_value, step, trigger=None, put=True):
    """an Ask whose `source` field is source_value (absent when put is False) through Worker.run -> (state, the facts written on CARD)"""
    body = {"kind": "Ask"}
    if put: body["source"] = source_value
    st.add(ASK, body)
    st.add(AID, auto(step, trigger)); w.autos[AID] = dict(st.n[AID]); w.eff.pop(AID, None)
    item = u(next(N)); st.add(item, {"kind": "Work"})
    ib = {"automation": AID, "automation_rev": 1, "trigger": "t", "input": {"node": ASK}, "depth": 1}
    if trigger and "every" in trigger: ib["input"] = {}
    n0 = len(st.n[CARD]["facts"])
    W.LOCAL.started, W.LOCAL.writes, W.LOCAL.applied, W.LOCAL.run_as, W.LOCAL.item = W.now(), 0, 0, None, item
    r = w.run(item, ib)
    return r.get("state") or ("refused" if r.get("refused") else r), st.n[CARD]["facts"][n0:], r


STEP = {"action": "write_fact", "on": CARD, "body": {"kind": "gate", "verdict": "GO"}, "source": {"copy": "record.source"}}
PLAIN = {"action": "write_fact", "on": CARD, "body": {"kind": "note"}}

# the checker (automation.v1): the shape only
check("checker: source {copy: record.<field>} is accepted", A.check_automation(auto(STEP)) is None, A.check_automation(auto(STEP)))
check("checker: source {copy: fact.<field>} is accepted", A.check_automation(auto(dict(STEP, source={"copy": "fact.source"}))) is None)
check("checker: no source is accepted, as before", A.check_automation(auto(PLAIN)) is None)
for bad, what in ((GOOD, "a literal text"), ({"copy": "record.a.b"}, "a deeper path"), ({"copy": "prev.source"}, "prev"),
                  ({"copy": "answer.source"}, "answer"), ({"copy": "failure.source"}, "failure"), ({"copy": "trigger.person"}, "trigger"),
                  ({"copy": "record.source", "as": "link", "hosts": ["a.b"]}, "a converted copy"), ({"copy": "node"}, "the node id"),
                  ({"copy": "record.source\n"}, "a trailing newline"), ({"copy": ["record.source"]}, "a list"), ({"template": "review:{x}"}, "a template"),
                  ({}, "empty"), (None, "null")):
    check("checker: source as %s is refused" % what, A.check_automation(auto(dict(STEP, source=bad))) is not None, bad)

# run: the positive case
s, f, r = run(GOOD, STEP)
check("run: a review: source is copied from the trigger record", s == "done" and len(f) == 1 and f[0]["source"] == GOOD, (s, f, r))
check("...and the fact is by run_as", f and f[0]["by"] == ME, f)
s, f, r = run("build:ci/run/123", STEP)
check("run: a build: source is copied too", s == "done" and f and f[0]["source"] == "build:ci/run/123", (s, f))
s, f, r = run("review:" + "a" * 200, STEP)
check("run: 200 characters after the prefix is the top, accepted", s == "done" and f and f[0]["source"] == "review:" + "a" * 200, (s, f))
# run: no source keeps automation:<id>
s, f, r = run(GOOD, PLAIN)
check("run: without source the fact's source is automation:<id>, as before", s == "done" and f and f[0]["source"] == "automation:%s" % AID and f[0]["by"] == ME, (s, f))
# run: refusals, each writing nothing
for val, what in (("broker:x/abc", "the broker's own prefix"), ("automation:%s" % AID, "the worker's own automation: prefix"),
                  ("reviews:abc", "another prefix that starts alike"), ("REVIEW:abc", "another case"), ("x-review:abc", "a prefix not at the start"),
                  ("review:" + "a" * 201, "an over-long value"), ("review:ab", "too short after the prefix"), ("review:", "the prefix alone"),
                  ("review:ab c", "a space"), ("review:abc\n", "a trailing newline"), ("review:abcé", "a non-ASCII letter"),
                  ("review:{{record.x}}", "a template's braces"), (42, "a number"), (True, "a boolean"), (["review:abc"], "a list"),
                  ({"v": "review:abc"}, "an object"), (None, "null")):
    s, f, r = run(val, STEP)
    check("run: %s is refused, nothing written" % what, s == "refused" and f == [] and "source copy refused" in json.dumps(r), (val, s, f, r))
s, f, r = run(None, STEP, put=False)
check("run: an absent field is refused, nothing written (no fallback to automation:<id>)", s == "refused" and f == [], (s, f, r))
# run: a literal or deeper source that got past the checker (an automation node written before it) is still refused by the run
for bad in (GOOD, {"copy": "record.a.b"}, {"copy": "prev.source"}, {"copy": "record.source", "as": "link"}):
    try: W.fact_source(dict(STEP, source=bad), {"record": {"source": GOOD, "a": {"b": GOOD}}, "prev": {"source": GOOD}}, AID); got = "written"
    except W.Refused as e: got = str(e)
    check("run: source %s is refused even past the checker" % json.dumps(bad), got.startswith("source copy refused"), got)
# run: fact.<field> reads the trigger fact's body
check("run: fact.<field> copies from the trigger fact", W.fact_source(dict(STEP, source={"copy": "fact.source"}), {"fact": {"source": "build:x/1"}}, AID) == "build:x/1")
# run: a schedule has no trigger record (rule 9): refused before any step
s, f, r = run(GOOD, STEP, trigger={"every": 3600})
check("run: a schedule whose step copies a source is refused (no trigger record), nothing written", f == [] and "refused" in json.dumps(r), (s, f, r))
# the fixed list
check("the prefix list is fixed and short: review:, build:", A.SOURCE_PREFIXES == ("review:", "build:"))

print("\n".join(BAD))
print("worker source: %d green, %d red" % (OK[0], len(BAD)))
sys.exit(1 if BAD else 0)
