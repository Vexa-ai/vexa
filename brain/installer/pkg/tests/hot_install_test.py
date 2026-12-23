"""python3 installer/pkg/tests/hot_install_test.py · the one install path (pkg/hot.py), with no brain: the order (a used package
the brain has outside the declared range goes in first, in layer order), the lock (one holder per brain; free when its pid
dies), the version (a changed folder at the installed version is refused with "bump <pkg> to X.Y.Z+1"; --bump writes it into
package.py), the token race (threads renewing at once: one refresh, no shared tmp file), the core's "bound" (retried later,
then smaller, the Installed record last) and the real-data stop. The boundary is pkg/source.py packages_only(): source_test.py.
"""
import contextlib
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import INSTALLER, PACKAGES, SAMPLES

from pkg import hot, wire
from pkg.disk import folders, from_disk
from pkg.install import BROKER, plan, release_state, unlanded
from fake import FakeBrain

SOURCES, WHERE = from_disk(PACKAGES, SAMPLES), folders(PACKAGES, SAMPLES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def install(brain, name, sources=SOURCES):
    brain.apply(plan(name, sources(name), brain, deps=sources)["ops"])


# ── order ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

brain = FakeBrain()
install(brain, "base")
got = hot.order(["sample"], brain, SOURCES, WHERE)
check("a used package the brain does not have goes in first, in layer order", [n for n, _ in got] == ["shell", "sample"], got)
check("and says why", "uses Shell ^" in dict(got)["shell"], got)
install(brain, "shell")
check("in range: only the named one", [n for n, _ in hot.order(["sample"], brain, SOURCES, WHERE)] == ["sample"])
have = json.loads(brain.read("installed:shell")["body"])["version"]
brain.records[brain.sid("installed:shell")]["body"] = json.dumps(dict(json.loads(brain.read("installed:shell")["body"]), version="0.0.1"))
check("out of range (the «this brain has Jobs 1.8.0» case): it goes in first",
      [n for n, _ in hot.order(["sample"], brain, SOURCES, WHERE)] == ["shell", "sample"])
brain.records[brain.sid("installed:shell")]["body"] = json.dumps(dict(json.loads(brain.read("installed:shell")["body"]), version=have))
try:
    hot.order(["nosuch"], brain, SOURCES, WHERE)
    check("an unknown name is refused", False)
except Exception as e:
    check("an unknown name is refused by name", "nosuch" in str(e), e)

# ── version: same / changed (refused) / --bump ─────────────────────────────────────────────────────────────────────────────

install(brain, "sample")
sample = json.loads(brain.read("installed:sample")["body"])["version"]
check("the same folder: same, nothing to write", release_state("sample", SOURCES("sample"), brain, deps=SOURCES) == ("same", sample))


def edited(folder):
    files = SOURCES(folder)
    return dict(files, **{"package.py": files["package.py"] + b"\n# a change\n"}) if folder == "sample" else files
edited.names = SOURCES.names

nxt = sample.split(".")
nxt[-1] = str(int(nxt[-1]) + 1)
nxt = ".".join(nxt)
check("a changed folder at the installed version: changed, one patch on",
      release_state("sample", edited("sample"), brain, deps=edited) == ("changed", nxt))
line = hot.one(None, [PACKAGES, SAMPLES], "sample", {"holder": "t"}, {"bump": False, "git": False, "log": False}, brain, edited, WHERE, None, release_state)
check("refused in one line: «bump sample to X.Y.Z+1»", line.get("ok") is False and line["refused"].startswith("bump sample to %s" % nxt), line)

tmp = tempfile.mkdtemp()
try:
    shutil.copy(os.path.join(WHERE["sample"], "package.py"), tmp)
    hot.bump(tmp, nxt)
    source = open(os.path.join(tmp, "package.py")).read()
    check("--bump writes the new version into package.py", '"%s"' % nxt in source and '"%s"' % sample not in source.split("Package(")[1][:200])
finally:
    shutil.rmtree(tmp)

# ── lock ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

tmp = tempfile.mkdtemp()
try:
    child = subprocess.Popen([sys.executable, "-c", "import sys,time; sys.path.insert(0, %r)\nfrom pkg.hot import Lock\n"
                              "with Lock('https://brain.test', 'other-session', folder=%r):\n print('held', flush=True); time.sleep(60)"
                              % (INSTALLER, tmp)], stdout=subprocess.PIPE, text=True)
    child.stdout.readline()
    t = time.time()
    try:
        with hot.Lock("https://brain.test", "me", wait=0.5, folder=tmp):
            check("a held lock is not taken twice", False)
    except hot.Busy as e:
        check("a held lock waits, then says who holds it", "other-session" in str(e) and str(child.pid) in str(e), e)
    with hot.Lock("https://other.test", "me", wait=0.5, folder=tmp):
        check("another brain's lock is its own", True)
    child.kill()
    child.wait()
    with hot.Lock("https://brain.test", "me", wait=2, folder=tmp) as lock:
        check("free the moment its holder's pid dies", '"me"' in open(lock.path).read())
finally:
    shutil.rmtree(tmp)

# ── the token race ─────────────────────────────────────────────────────────────────────────────────────────────────────────

tmp = tempfile.mkdtemp()
kept_home, kept_http = wire.HOME, wire.http
try:
    wire.HOME = tmp
    O = "https://brain.test"
    wire.save_store(O, {"access_token": "old", "expires": 0, "refresh_token": "r0", "client_id": "c",
                        "token_endpoint": O + "/token"})
    calls, live = [], {"r0"}

    def http(method, url, body=None, headers=None, form=False, timeout=120):
        calls.append(body["refresh_token"])
        time.sleep(0.05)
        if body["refresh_token"] not in live:                 # a refresh token turns on each use
            return 400, {}, b'{"error_description": "refresh token used"}'
        live.discard(body["refresh_token"])
        live.add("r%d" % len(calls))
        return 200, {}, json.dumps({"access_token": "a%d" % len(calls), "refresh_token": "r%d" % len(calls), "expires_in": 3600}).encode()
    wire.http = http
    got, errors = [], []

    def renew():
        try:
            got.append(wire.access_token(O))
        except BaseException as e:
            errors.append(repr(e))
    threads = [threading.Thread(target=renew) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    check("twelve threads renewing at once: one refresh, one token, no error", len(calls) == 1 and set(got) == {"a1"} and not errors,
          (calls, set(got), errors[:2]))
    got.clear()
    stale = wire.access_token(O)
    threads = [threading.Thread(target=lambda: got.append(wire.access_token(O, renew=True))) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    check("after a 401, threads renewing at once each get a live token", all(g != stale for g in got) and len(got) == 6, got)

    errors.clear()

    def saves():
        try:
            for i in range(40):
                wire.save_store(O, {"access_token": "x%d" % i, "refresh_token": "r", "client_id": "c"})
        except BaseException as e:
            errors.append(repr(e))
    threads = [threading.Thread(target=saves) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    check("eight writers saving at once: no FileNotFoundError, no tmp left", not errors and not [f for f in os.listdir(tmp) if f.endswith(".tmp")],
          errors[:2])
finally:
    wire.HOME, wire.http = kept_home, kept_http
    shutil.rmtree(tmp)

# ── the core's "bound" ─────────────────────────────────────────────────────────────────────────────────────────────────────


class Bounded:
    """a core whose batch runs past its bound above `most` ops"""
    batch_takes, batch_ops = set(), None

    def __init__(self, most):
        self.most, self.batches = most, []

    def call(self, tool, arguments):
        ops = arguments["ops"]
        if len(ops) > self.most:
            raise wire.Refused('{"status": 503, "error": "the transaction ran past the bound (30s): retry smaller", "reason": "bound"}')
        self.batches.append([op["n"] for op in ops])
        return {"results": [{"id": "id%d" % op["n"], "rev": 1} for op in ops]}


ops = [{"op": "node", "key": "k%d" % i, "n": i} for i in range(10)]
client, waits = Bounded(4), []
written = wire.write_bounded(client, ops, tail=8, wait=0, sleep=waits.append)
check("«bound»: retried once later, then smaller", waits and client.batches and all(len(b) <= 4 for b in client.batches), client.batches)
check("every op written once, in order, the Installed record's ops last and together",
      sum(client.batches, []) == list(range(10)) and client.batches[-1] == [8, 9], client.batches)
check("the answer has every op's result, as one batch's would", [r["id"] for r in written["answer"]["results"]] == ["id%d" % i for i in range(10)])
try:
    wire.write_bounded(Bounded(100), ops)
    check("a batch that fits is one batch", True)
    wire.write_bounded(Bounded(0), ops[:1], wait=0, sleep=lambda s: None)
    check("one op past the bound alone is refused", False)
except wire.Refused as e:
    check("one op past the bound alone is refused, by name", "even alone" in str(e), e)

# ── real data ──────────────────────────────────────────────────────────────────────────────────────────────────────────

fb = FakeBrain()
kind_id = fb.add("kind:Thing", {"kind": "Kind", "name": "Thing", "fields": {"a": {}, "b": {}}})
auto_id = fb.add("automation:fill", {"kind": "Automation", "name": "fill", "trigger": {"every": 60, "for_each": {"kind": "Thing"}}, "steps": [1]})
clean = {"ops": [{"op": "edit", "id": kind_id, "rev": 1, "set": {"fields": {"a": {}, "b": {}, "c": {}}}},
                 {"op": "edit", "id": auto_id, "rev": 1, "set": {"interval": 5}}], "report": {}}
check("adding a field, an unchanged sweep: no words needed", hot.needs_words(clean, fb) == [], hot.needs_words(clean, fb))
dirty = {"ops": [{"op": "edit", "id": kind_id, "rev": 1, "set": {"fields": {"a": {}}}},
                 {"op": "edit", "id": auto_id, "rev": 1, "set": {"steps": [1, 2]}},
                 {"op": "node", "key": "automation:new", "body": json.dumps({"kind": "Automation", "name": "sweep", "trigger": {"every": 9, "for_each": {"kind": "Person"}}})},
                 {"op": "end", "id": "x1", "reason": "retired"}], "report": {"retired_tools": ["old_tool"]}}
why = hot.needs_words(dirty, fb)
check("a field removed, a sweep changed or new, a seed ended: each named", len(why) == 5 and any("removes Thing fields b" in w for w in why)
      and sum("over existing records" in w for w in why) == 2 and any("ends x1" in w for w in why) and any("old_tool" in w for w in why), why)

# the report fails closed: only the harmless keys (and those that describe) pass; anything else stops
def stops(report, accept=()):
    return hot.needs_words({"ops": [], "report": dict({"package": "P", "version": "1.0.1", "digest": "d"}, **report)}, fb, accept)
why = stops({"made_substrate": [{"node": "n1", "kind": "Thing"}]})
check("made_substrate stops (people's change grants taken away)", len(why) == 1 and "substrate" in why[0] and "n1" in why[0], why)
why = stops({"marked_for_deletion": ["n2"]})
check("marked_for_deletion stops", len(why) == 1 and "marks 1 record(s) for deletion" in why[0], why)
why = stops({"made_substrate": [{"node": "n1", "kind": "T"}], "marked_for_deletion": ["n2"]})
check("both, in one plan with a fact and an unlink (security's proof): both named", len(why) == 2, why)
why = stops({"some_new_key": ["x"]})
check("an unknown report key stops (fail closed)", why == ['report.some_new_key: 1 (["x"])'], why)
check("an unknown key that is empty does not", stops({"some_new_key": []}) == [])
check("kind_changed and retire_unread stop", len(stops({"kind_changed": [{"key": "k"}], "retire_unread": "KeyError: x"})) == 2)
check("default_updated passes", stops({"default_updated": ["setup:x"]}) == [])
check("created, changed, unchanged, granted, unended pass",
      stops({"created": ["a"], "changed": ["b"], "unchanged": ["c"], "granted": ["d"], "unended": ["e"]}) == [])
check("a compatibility with no misfit passes; with one it stops",
      stops({"compatibility": {"Thing": {"nodes": 3, "misfit": 0, "misfits": []}}}) == []
      and len(stops({"compatibility": {"Thing": {"nodes": 30, "misfit": 1, "misfits": [{"id": "n"}]}}})) == 1)
why = stops({"created": ["a"]}, accept=("Thing",))
check("--accept-misfits needs the operator's words", len(why) == 1 and "--accept-misfits Thing" in why[0], why)

# ── owners: a file that cannot be read refuses ─────────────────────────────────────────────────────────────────────────

tmp = tempfile.mkdtemp()
was = os.environ.get("VEXA_PKG_RUN")
try:
    os.environ["VEXA_PKG_RUN"] = tmp
    check("no owners file: nobody owns a package", hot.owners() == {}, hot.owners())
    os.mkdir(os.path.join(tmp, "hot-owners.txt"))
    try:
        hot.owners()
        check("an owners file that cannot be read refuses", False)
    except hot.Refused as e:
        check("an owners file that cannot be read refuses, by path", "hot-owners.txt" in str(e), e)
    os.rmdir(os.path.join(tmp, "hot-owners.txt"))
    with open(os.path.join(tmp, "hot-owners.txt"), "w") as f:
        f.write("# owners\nSample s1 since today\nothers anyone\n")
    check("the owners file read", hot.owners() == {"sample": "s1"}, hot.owners())
finally:
    os.environ.pop("VEXA_PKG_RUN") if was is None else os.environ.__setitem__("VEXA_PKG_RUN", was)
    shutil.rmtree(tmp)

# ── --gap: a record written before the install, once ───────────────────────────────────────────────────────────────────

real_open, real_gaps, real_run, asked = wire.Mcp.open, hot.gaps, hot.run, []
wire.Mcp.open, hot.gaps, hot.run = lambda self: self, lambda client, pairs: asked.append(tuple(pairs)), lambda *a, **k: asked.append(a[2]) or []
try: hot.main([PACKAGES, SAMPLES, "sample", "--gap", "operator:limits=x", "--brain", "http://127.0.0.1:9", "--token-file", __file__])
except (Exception, SystemExit) as e: asked.append(repr(e))
finally: wire.Mcp.open, hot.gaps, hot.run = real_open, real_gaps, real_run
check("--gap with a package's name, as with --all: written before the install", asked == [("operator:limits=x",), ["sample"]], asked)
real_write, said = wire.write_batch, io.StringIO()
def held(*a, **k): raise wire.Held("already has")
wire.write_batch = held
try:
    with contextlib.redirect_stdout(said): hot.gaps(type("Client", (), {"caller": lambda self: hot.EVERYONE, "call": lambda self, *a: {}})(), ["operator:limits=" + __file__])
finally: wire.write_batch = real_write
check("--gap of a record already there: left as it is, and said", json.loads(said.getvalue()) == {"gap": "operator:limits", "existing": True}, said.getvalue())

# ── old flags: refused, never consumed ─────────────────────────────────────────────────────────────────────────────────────

for old in (["--commit", "abc123", "--hot", "sample"], ["--hot", "--branch", "sample"], ["--commit=abc", "sample"]):
    try:
        hot.parse(old)
        check("%s refused" % old[0], False)
    except SystemExit as e:
        check("%s is refused with a clear message" % " ".join(old), "is gone" in str(e), e)
check("--hot still parses", hot.parse(["--hot", "--all", "--dry-run"]) == ({"--hot": True, "--all": True, "--dry-run": True}, []))

# ── private: the saved patch and the lock file are 0600 ────────────────────────────────────────────────────────────────────

tmp = tempfile.mkdtemp()
try:
    with hot.private():
        with open(os.path.join(tmp, "p.patch"), "wb") as f:
            f.write(b"x")
    with hot.Lock("https://brain.example", "me", wait=1, folder=os.path.join(tmp, "locks")) as lock:
        mode = os.stat(lock.path).st_mode & 0o777
    check("a patch written under private() is 0600", os.stat(os.path.join(tmp, "p.patch")).st_mode & 0o777 == 0o600)
    check("the lock file is 0600", mode == 0o600, oct(mode))
finally:
    shutil.rmtree(tmp)

# ── --all: every package in ONE batch ──────────────────────────────────────────────────────────────────────────────────────

CALLER, ALL_ID = "11111111-1111-4111-8111-111111111111", "00000000-0000-0000-0000-000000000001"


def missing(record_id):
    return wire.Refused(json.dumps({"status": 404, "error": "not found", "id": record_id}))


from pkg import livecore
real_healthz = livecore.healthz
livecore.healthz = lambda origin: {} if origin.endswith(".core.test") else real_healthz(origin)


class Core:
    """an MCP client over a core kept in memory (as wire_test's): whoami, get_node, walk, find and batch, all or none. Whatever names a
    record it does not have is its 404, as the real one answers, but for by_hand: what every brain has and no package makes"""
    by_hand = {CALLER, ALL_ID, BROKER, wire.key_id(CALLER, "operator:group"), wire.key_id(CALLER, "operator:connections")}
    batch_takes = {"ops", "request_id", "dry_run"}

    def __init__(self):
        # Different fixtures can publish different content at the same version.
        # Release caches are keyed by origin and record id.
        self.origin = "http://%s.core.test" % uuid.uuid4().hex
        self.records, self.grants, self.links, self.ended, self.batches = {}, {}, set(), set(), []

    def fork(self):
        return self

    def one_setup_a_key(self, setup_id, links, records):
        """core/sql/64-declarations.sql: a key that the newest landed Setup of another name holds refuses the landing"""
        body_of = lambda i: json.loads(records[i]["body"])
        held = lambda i: {body_of(s_)["key"] for s_, d, k in links if d == i and k == "in" and body_of(s_).get("kind") == "GlobalDeclaration"}
        landed = {}
        for i in [d for s_, d, k in links if s_ == ALL_ID and k == 110]:
            name, version = body_of(i).get("name"), body_of(i).get("version", 0)
            landed[name] = max(landed.get(name, (0, "")), (version, i))
        for name, (_, i) in landed.items():
            if name != body_of(setup_id).get("name") and held(i) & held(setup_id):
                raise wire.Refused(json.dumps({"status": 409, "error": "declaration %s is landed by setup %s: one setup a key" % (min(held(i) & held(setup_id)), name)}))

    def call(self, tool, a):
        if tool == "whoami":
            return {"caller": CALLER}
        if tool == "get_node":
            if a["id"] not in self.records:
                raise wire.Refused(json.dumps({"status": 404}))
            links = [{"id": d, "kind": k, "dir": "out"} for (s_, d, k) in self.links if s_ == a["id"]]
            links += [{"id": s_, "kind": k, "dir": "in"} for (s_, d, k) in self.links if d == a["id"]]
            return dict(self.records[a["id"]], facts=[], links=links, grants=self.grants.get(a["id"], []),
                        **({"ended": "x"} if a["id"] in self.ended else {}))
        if tool == "walk":
            if a["node"] not in self.records:            # as core/api/reads.py walk
                raise missing(a["node"])
            return {"results": [{"id": s_ if a["dir"] == "in" else d} for (s_, d, k) in self.links if (d if a["dir"] == "in" else s_) == a["node"] and k == a["kind"]]}
        if tool == "find":
            return {"results": [{"id": i, "kind": json.loads(r["body"])["kind"]} for i, r in self.records.items()
                                if "kind" not in a or json.loads(r["body"])["kind"] == a["kind"]]}
        if tool == "batch":
            self.batches.append(len(a["ops"]))
            if a.get("dry_run"):
                return {"results": [{} for _ in a["ops"]], "dry_run": True}
            records, grants, links, ended = json.loads(json.dumps(self.records)), json.loads(json.dumps(self.grants)), set(self.links), set(self.ended)
            results = []
            for op in a["ops"]:
                for named in (op[x] for x in ("id", "src", "dst") if x in op):
                    if named not in records and named not in self.by_hand:
                        raise missing(named)
                if op["op"] == "install":
                    results.append({"installing": True})
                elif op["op"] == "node":
                    record_id = wire.key_id(CALLER, op["key"])
                    if record_id in records:
                        raise wire.Refused(json.dumps({"status": 409, "error": "exists " + op["key"]}))
                    records[record_id] = {"id": record_id, "rev": 1, "body": op["body"]}
                    results.append({"id": record_id, "rev": 1})
                elif op["op"] == "edit":
                    record = records[op["id"]]
                    if record["rev"] != op["rev"]:
                        raise wire.Refused(json.dumps({"status": 409, "error": "stale rev"}))
                    body = json.loads(op["body"]) if "body" in op else dict(json.loads(record["body"]), **op.get("set", {}))
                    for field in op.get("unset", []):
                        body.pop(field, None)
                    record["body"], record["rev"] = json.dumps(body), record["rev"] + 1
                    results.append({"id": op["id"], "rev": record["rev"]})
                else:
                    if op["op"] == "link" and op["kind"] in ("see", "change"):
                        held = grants.setdefault(op["dst"], [])
                        if {"holder": op["src"], "kind": op["kind"]} not in held:
                            held.append({"holder": op["src"], "kind": op["kind"]})
                    elif op["op"] == "link":
                        if op["kind"] == 110 and op["dst"] not in records:
                            raise wire.Refused(json.dumps({"status": 404, "error": "a landing on a missing Setup"}))
                        if op["kind"] == 110:
                            self.one_setup_a_key(op["dst"], links, records)
                        links.add((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "unlink" and op["kind"] in ("see", "change"):
                        grant = {"holder": op["src"], "kind": op["kind"]}
                        grants[op["dst"]] = [g for g in grants.get(op["dst"], []) if g != grant]
                    elif op["op"] == "unlink":
                        links.discard((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "end":
                        ended.add(op["id"])
                    elif op["op"] == "unend":
                        ended.discard(op["id"])
                    results.append({"ok": True})
            self.records, self.grants, self.links, self.ended = records, grants, links, ended
            return {"results": results}


def all_at_once(core, names, land=True, dry_run=False, SOURCES=SOURCES, **more):
    B = wire.LiveBrain(core).warm()
    todo = hot.order(names, B, SOURCES, WHERE)
    opts = {"holder": "t", "git": False, "log": False, "tests": False, "land": land, "dry_run": dry_run, **more}
    return hot.combined(core, (PACKAGES, SAMPLES), todo, opts, B, hot.live_sources(SOURCES, WHERE, {n for n, _ in todo}), WHERE)


from pkg.__main__ import install as install_one
core = Core()
def base_shell(core):          # Base and the Shell, installed here one by one, first
    return all(install_one(core, (PACKAGES, SAMPLES), n)["ok"] for n in ("base", "shell"))


check("--all: Base and Shell by themselves first", base_shell(core))
before = len(core.batches)
lines, done = all_at_once(core, ["feed", "sample"], land=False)
check("--all on two packages (Feed, Sample), --no-land: exactly ONE batch write, every op of both in it",
      core.batches[before:] == [done["ops"]] and done["batches"] == 1 and done["writing"] == 2 and done["ok"], (core.batches[before:], done))
check("--all: in layer order", [l["package"] for l in lines] == ["feed", "sample"], lines)
check("--all: the plan after writes nothing, for each", all(l["ok"] for l in lines), [l.get("after") for l in lines])

core = Core()
base_shell(core)
before = len(core.batches)
lines, done = all_at_once(core, ["feed", "sample"])
check("--all, landing: one batch includes all ordered landings",
      core.batches[before:] == [done["ops"] + 1 + done["landings"]] and done["batches"] == 1 and done["landings"] >= 1
      and done["ok"], (core.batches[before:], done))
check("--all, landing: the plan after writes nothing", all(l["ok"] for l in lines), [l.get("after") for l in lines])

real = hot.needs_words
for stopped in ("Feed", "Sample"):
    core = Core()
    base_shell(core)
    before, held = len(core.batches), dict(core.records)
    hot.needs_words = lambda planned, B, accept=(), who=stopped: ([hot.MISFITS + "test-key"] if planned["report"]["package"] == who
                                                                  else real(planned, B, accept))
    try:
        lines, done = all_at_once(core, ["feed", "sample"])
    finally:
        hot.needs_words = real
    check("--all: a stop in %s writes nothing for both, and names the package and the key" % stopped,
          core.batches[before:] == [] and core.records == held and not done["ok"] and done["batches"] == 0
          and any(s.startswith(stopped.lower() + ": " + hot.MISFITS + "test-key") for s in done["stops"]), (core.batches[before:], done))

core = Core()
base_shell(core)
before, held = len(core.batches), dict(core.records)
lines, done = all_at_once(core, ["feed", "sample"], dry_run=True)
check("--all --dry-run: one dry batch, nothing kept", core.batches[before:] == [done["ops"] + 1 + done["landings"]] and core.records == held
      and done["dry_run"] and done["ok"], (core.batches[before:], done))


# the landing batch fails after the records are written: said, ok False, and every package still finished
class NoLanding(Core):
    down = False

    def call(self, tool, a):
        if tool == "batch" and self.down and any(op.get("kind") == 110 for op in a["ops"]):
            raise wire.Refused(json.dumps({"status": 503, "error": "down"}))
        return Core.call(self, tool, a)


core = NoLanding()
base_shell(core)
core.down = True
finished, real_finish = [], hot.finish
hot.finish = lambda client, name, line, *rest: (finished.append(name), real_finish(client, name, line, *rest))[1]
try:
    before = len(core.batches)
    try:
        all_at_once(core, ["feed", "sample"])
        refused = False
    except wire.Refused:
        refused = True
finally:
    hot.finish = real_finish
check("landing refusal leaves neither package written", refused and len(core.batches) == before and not finished
      and all(wire.key_id(CALLER, "installed:" + n) not in core.records for n in ("sample", "feed")))


# a landing past the core's bound (15 Dec, 21:44Z: five in one batch, 30 s, three times): one batch each, the others land, --land finishes it
class Bound(Core):
    """the core has no time for the landings of `slow` (how many times more); after that it lands them; lost: it lands, the answer is lost"""
    slow, lost, tries = {}, set(), 0

    def call(self, tool, a):
        lands = [op["dst"] for op in a["ops"] if op.get("kind") == 110] if tool == "batch" and not a.get("dry_run") else []
        self.tries += len(lands)
        if any(self.slow.get(d, 0) > 0 for d in lands):
            self.slow = {d: n - 1 for d, n in self.slow.items()}
            raise wire.Refused(json.dumps({"status": 503, "error": "the transaction ran past the bound (30s): retry smaller", "reason": "bound"}))
        answer = Core.call(self, tool, a)
        if self.lost & set(lands):
            raise OSError("the answer was lost")
        return answer


SETUP = wire.key_id(CALLER, "setup:sample/%s" % hot.load("sample", from_disk(SAMPLES)("sample")).line["version"])
at_version = lambda *names: ["%s@%s" % (n, hot.load(n, SOURCES(n)).line["version"]) for n in names]
landed_now = lambda core: any(d == SETUP and k == 110 for _, d, k in core.links)
real_wait, hot.LAND_WAIT = hot.LAND_WAIT, 0
core = Bound(); base_shell(core); core.slow = {SETUP: 1}
before = len(core.batches)
try:
    all_at_once(core, ["feed", "sample"])
    refused = False
except wire.Refused as exc:
    refused = wire.bound(exc)
check("a bound never splits a multi-package write", refused and len(core.batches) == before)

for label, slow, lost, ok in (("once: sent once more, and landed", 1, False, True), ("twice: said, its records written", 2, False, False), ("never, but its answer lost: the brain is asked, no second landing", 0, True, True)):
    core = Bound(); base_shell(core); all_at_once(core, ["feed"]); core.slow, core.lost, core.tries = {SETUP: slow}, {SETUP} if lost else set(), 0
    lines, done = all_at_once(core, ["sample"]); line = next(l for l in lines if l["package"] == "sample")
    check("a landing past the bound " + label, done["ok"] is ok and landed_now(core) is ok and line["ok"] is ok and core.tries == done["landings"] + (slow if slow < 2 else 1)
          and core.records.get(wire.key_id(CALLER, "installed:sample")) is not None, (core.tries, done, line))
    if slow == 2:
        check("  the others are whole; the line says only the landing is missing", line["landed"] is False and line["whole"] is True
              and all(l["ok"] for l in lines if l is not line) and "--land %s " % at_version("sample")[0] in done["refused"], (lines, done))
        kept_records, before = json.dumps(core.records, sort_keys=True), len(core.batches)
        got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "op", "log": False})
        check("--land: finishes it with one batch of its one link: nothing planned, no record touched", got[-1]["ok"] and got[0]["landed"] and landed_now(core)
              and core.batches[before:] == [2] and json.dumps(core.records, sort_keys=True) == kept_records, (got, core.batches[before:]))
        got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "op", "log": False})
        check("--land again: already landed, nothing sent", got[-1]["ok"] and got[0]["state"] == "same" and len(core.batches) == before + 1, got)
        got = hot.land_installed(core, (PACKAGES, SAMPLES), ["nothere@1.0.0"], {"holder": "op", "log": False})
        check("--land of what is not installed: refused, nothing sent", not got[-1]["ok"] and len(core.batches) == before + 1, got)
core = Bound(); base_shell(core); core.slow = {"b": 9}
core.records.update({n: {"id": n, "rev": 1, "body": "{}"} for n in "abc"})
sent, failed = hot.land_each(core, [(n, {"op": "link", "src": ALL_ID, "dst": n, "kind": 110}) for n in "abc"])
check("landings stop at the first that fails: the ones before it landed, the ones after it not tried", len(sent) == 1 and list(failed) == ["b", "c"]
      and "not tried, after b" in failed["c"] and [d for _, d, k in core.links if k == 110 and d in "abc"] == ["a"], (sent, failed))


# a run that dies between its write and a landing: the same install again finishes it, no new version, nothing written twice
class Dies(Core):
    """the run is killed at its landing number `at` (0: before the first, so right after the records are written)"""
    at = None

    def call(self, tool, a):
        lands = tool == "batch" and not a.get("dry_run") and any(op.get("kind") == 110 for op in a["ops"])
        if lands and self.at is not None and len(a["ops"]) > 2:
            # Reconstruct a partially landed installation from the previous protocol.
            links = [op for op in a["ops"] if op.get("kind") == 110]
            Core.call(self, tool, dict(a, ops=[op for op in a["ops"] if op not in links] + links[:self.at]))
            raise KeyboardInterrupt
        if lands and self.at == 0:
            raise KeyboardInterrupt
        if lands and self.at is not None:
            self.at -= 1
        return Core.call(self, tool, a)


FOUR = [n for n, _ in hot.order(["base", "shell", "feed", "sample"], FakeBrain(), SOURCES, WHERE)]
setup_of = lambda n: wire.key_id(CALLER, "setup:%s/%s" % (n, hot.load(n, SOURCES(n)).line["version"]))
landed_of = lambda core: [n for n in FOUR if (ALL_ID, setup_of(n), 110) in core.links]
real_served, hot.check_served = hot.check_served, lambda origin, files: {"differ": []}      # the stand-in serves no files
for at in range(len(FOUR)):
    core = Dies(); core.at = at
    try:
        all_at_once(core, FOUR); died = False
    except KeyboardInterrupt:
        died = True
    core.at, records, before = None, json.dumps(core.records, sort_keys=True), len(core.batches)
    B = wire.LiveBrain(core).warm()
    check("a run killed after %d of 4 landings: every record is in, the rest is seen as not landed, in order" % at, died and landed_of(core) == FOUR[:at]
          and [n for n in FOUR if unlanded(B, n)] == FOUR[at:] and [n for n in hot.changed_packages(B, SOURCES, WHERE) if n in FOUR] == FOUR[at:], landed_of(core))
    lines, done = all_at_once(core, FOUR)
    check("  the same install again lands the rest in one batch; no record is written, no version moves", done["ok"] and landed_of(core) == FOUR
          and core.batches[before:] == [1 + len(FOUR[at:])] and json.dumps(core.records, sort_keys=True) == records
          and [l["state"] for l in lines] == ["same"] * at + ["unlanded"] * len(FOUR[at:]), (done, lines))
    before = len(core.batches)
    check("  and once more: nothing to do", all_at_once(core, FOUR)[1]["ok"] and len(core.batches) == before)

hot.check_served = real_served

# a package written and not landed holds up every other that uses it or refers to anything it declares
def with_text(**more):
    """the sources, with each package's package.py run through its edits [(old, new)]"""
    def files(name):
        out = SOURCES(name)
        for old, new in more.get(name, ()):
            assert out["package.py"].count(old.encode()) == 1, old
            out = dict(out, **{"package.py": out["package.py"].replace(old.encode(), new.encode())})
        return out
    files.names = SOURCES.names
    return files


def killed(names, at=0, first=("base", "shell", "feed"), core=None, **more):
    """a core with `first` in as they are, where a run of `names` as edited was killed at its landing number `at`"""
    core = core or Dies()
    all_at_once(core, list(first))
    core.at = at
    try: raise AssertionError("not killed: %s" % (all_at_once(core, list(names), SOURCES=with_text(**more)),))
    except KeyboardInterrupt: pass
    core.at = None
    return core


def tried(core, names, sources, **more):
    """(the lines, the summary, whether nothing was written) of one install"""
    before, held = len(core.batches), json.dumps(core.records, sort_keys=True)
    lines, done = all_at_once(core, names, SOURCES=sources, **more)
    return lines, done, len(core.batches) == before and json.dumps(core.records, sort_keys=True) == held


UP = ('Package("Feed", "1.0.0"', 'Package("Feed", "1.0.1"')
CLASS = lambda text: ("# ── Behaviour ─", text + "\n\n\n# ── Behaviour ─")          # one more class of Feed's
IMPORTS = ("seed, isin, fact_on, every, Package)", "seed, isin, fact_on, every, Package, Group, Declaration)")
PARCEL = CLASS('class Parcel(Named):\n    """A parcel."""')
KEY = [IMPORTS, CLASS('class Parcels(Declaration):\n    """a collection each account gets"""\n    key = "account.new:parcels"\n    value = {"body": {"kind": "Collection", "name": "Parcels"}, "rights": []}')]
CREW = [IMPORTS, CLASS('class Crew(Group):\n    """who runs the feed"""\n    key = "feed:crew"\n    name = "Crew"')]
SAMPLE_END = "\n\npackage = Package("
SAMPLE_IMPORTS = ("arg, Package\n", "arg, Package, Automation, Declaration, Collection, create_on, every, seed, record, copy\n")
def adds(text): return [SAMPLE_IMPORTS, (SAMPLE_END, "\n\n" + text + "\n" + SAMPLE_END)]
USES_IT = [('"Shell": "^2.0"}', '"Shell": "^2.0", "Feed": "^1.0"}')]
RUNS = 'class Counted(Automation):\n    """a story is made"""\n    scope = %s\n    trigger = create_on(kind=%r)\n    steps = [do.create(in_=%s, key={"key": copy(record.id), "space": seed("operator:group"), "prefix": "s"}, body={"kind": %r, "name": "n"})]\n    interval = 3600'
SHELF = 'class Shelf(Collection): pass\n\n\nclass Tick(Named):\n    """A line of the count."""\n\n\n'
sample_lands = lambda core: (ALL_ID, setup_of("sample"), 110) in core.links
real_served, hot.check_served = hot.check_served, lambda origin, files: {"differ": []}
for label, feed, sample, needs in (
        ("uses it, and Feed has a new field", [('    flow = Review\n', '    flow = Review\n    weight = Field(max=9)\n')], USES_IT, "its uses line"),
        ("uses it, names what its landed version declares", [PARCEL], USES_IT + adds(SHELF + RUNS % ("Shelf", "Item", "Shelf", "Tick")), "kind Item"),
        ("has a trigger on its Type, not in uses", [PARCEL], adds(SHELF + RUNS % ("Shelf", "Parcel", "Shelf", "Tick")), "kind Parcel"),
        ("creates a record of its Type, not in uses", [PARCEL], adds(SHELF + RUNS % ("Shelf", "Story", "Shelf", "Parcel")), "kind Parcel"),
        ("has an account.right on its new account.new key, not in uses", KEY,
         adds('class Right(Declaration):\n    """a right on what Feed gives each account"""\n    key = "account.right:parcels:@seed:operator:group"\n    value = {"kind": "see"}'), "account key parcels"),
        ("files in the account collection of its new key, not in uses", KEY, adds(SHELF + (RUNS % ("Shelf", "Story", '{"account": "parcels", "of": {"copy": "node"}, "grant": "example-feed"}', "Tick")).replace(
             "create_on(kind='Story')", 'every(3600, for_each={"kind": "Person", "grant": "example-feed"})').replace("copy(record.id)", '{"copy": "node"}')), "account key parcels"),
        ("names its Group as a place, not in uses", CREW, adds(SHELF + (RUNS % ("Shelf", "Story", "Shelf", "Tick")).replace('seed("operator:group")', 'seed("feed:crew")')), "record feed:crew"),
        ("asks its Connection, not in uses", [PARCEL],
         adds(SHELF + 'class Asks(Automation):\n    """asks the feed"""\n    scope = Shelf\n    trigger = every(3600)\n    steps = [do.request(connection="example-feed", call="items.list", as_="self")]\n    interval = 3600'), "connection example-feed"),
        ("has nothing to do with it", [PARCEL], [], None)):
    feed = [UP] + feed
    sources = with_text(feed=feed, sample=sample)
    core = killed(["feed"], feed=feed)
    lines, done, nothing = tried(core, ["sample"], sources); line = lines[0]
    said = [(u["package"], u["version"], u["landed"]) for u in line.get("unfinished", [])]
    if needs:
        check("Feed 1.0.1 is written and not landed, a package that %s: refused, nothing written, says what it needs and how to finish" % label,
              not done["ok"] and nothing and not sample_lands(core) and said == [("Feed", "1.0.1", "1.0.0")] and needs in line.get("refused", "")
              and "finish Feed first: install it, or pkg install --land feed@1.0.1" in line["refused"], (line, done))
        lines, done, _ = tried(core, ["feed", "sample"], sources)
        if not done["ok"] and done.get("needs_words"):  # do not replay an already committed plan
            lines, done, _ = tried(core, ["feed", "sample"], sources, accept_stops=[done["stops_sha256"]], words="a test, on a fake brain")
        check("  both named: both land together, Feed first", done["ok"] and sample_lands(core) and [l["package"] for l in lines] == ["feed", "sample"]
              and done["batches"] == 1 and core.batches[-1] == done["ops"] + 3, done)
    else:
        check("Feed 1.0.1 is written and not landed, a package that %s: it lands, and nothing is said of Feed" % label, done["ok"] and sample_lands(core) and not said, (line, done))
got = hot.run(killed(["feed"], feed=[UP, PARCEL]), (PACKAGES, SAMPLES), ["base"], {"holder": "t", "git": False, "log": False, "tests": False, "recheck": False, "seed": True})
check("a package the same run leaves alone is not held up", got[0]["ok"], got)

# Base written and not landed, with a link code the core does not know yet: whoever uses Base waits, and so would one that only names the code
LINKED = [('"Base", "', '"Base", "9.'), ]
base_py = SOURCES("base")["package.py"].decode()
version = hot.load("base", SOURCES("base")).line["version"]; newer = "%d.%d.%d" % (int(version.split(".")[0]), int(version.split(".")[1]), int(version.split(".")[2]) + 1)
LINKED = [('"Base", "%s"' % version, '"Base", "%s"' % newer), ("class About(LinkKind)", 'class Bundled(LinkKind): code = 199\nclass About(LinkKind)')]
core = killed(["base"], first=("base", "shell", "feed"), base=LINKED)
lines, done, nothing = tried(core, ["sample"], with_text(base=LINKED))
check("Base is written and not landed, with a new link code: a package that uses Base is refused, nothing written", not done["ok"] and nothing
      and "finish Base first: install it, or pkg install --land base@%s" % newer in lines[0]["refused"], lines)
held = json.dumps(core.records, sort_keys=True)          # the one-package path stops at the same question
try: install_one(core, (PACKAGES, SAMPLES), "sample"); why = ""
except hot.Refused as e: why = str(e)
check("  one package by itself (pkg.__main__.install): refused too, nothing written", "finish Base first" in why and json.dumps(core.records, sort_keys=True) == held, why)
from pkg import install as install_mod, refs
B = wire.LiveBrain(core).warm()
check("  and one that only names the code, with no uses line", [(u["package"], u["names"]) for u in install_mod.unfinished(B, "other", {}, {("link", 199): ["x"]})] == [("Base", ["link code 199"])])
check("  a tool and an identity are found the same way", install_mod.unfinished(wire.LiveBrain(killed(["feed"], feed=[UP, PARCEL])).warm(), "other", {}, {("tool", "add_part"): ["x"]})[0]["names"] == ["tool add_part"]
      and install_mod.unfinished(wire.LiveBrain(killed(["feed"], feed=[UP, PARCEL])).warm(), "other", {}, {("identity", "automations:feed"): ["x"]})[0]["names"] == ["identity automations:feed"])

# --land asks the same, with nothing compiled: two written and not landed
NAMES_IT = adds(SHELF + RUNS % ("Shelf", "Parcel", "Shelf", "Tick"))
core = killed(["feed", "sample"], feed=[UP, PARCEL], sample=NAMES_IT); before = len(core.batches)
got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "op", "log": False})
check("--land of it alone: refused, names Feed and what it needs there, nothing sent", not got[-1]["ok"] and got[0]["landed"] is False and "kind Parcel" in got[0]["refused"]
      and "finish Feed first" in got[0]["refused"] and len(core.batches) == before, got)
got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample") + ["feed@9.9.9"], {"holder": "op", "log": False})
check("--land of both, Feed at a wrong version: neither lands", not got[-1]["ok"] and len(core.batches) == before and not sample_lands(core) and all(not l["ok"] for l in got[:-1]), got)
try: hot.land_installed(core, (PACKAGES, SAMPLES), ["Feed@1.0.1"], {"holder": "op", "log": False}); why = ""
except hot.Refused as e: why = str(e)
check("--land Feed@1.0.1, a capital letter: refused in words, nothing sent", "small letters: feed" in why and len(core.batches) == before, why)
try: hot.land_installed(core, (PACKAGES, SAMPLES), ["feed@9.9.9", "feed@1.0.1"], {"holder": "op", "log": False}); why = ""
except hot.Refused as e: why = str(e)
check("--land of one name at two versions: refused, both named, nothing sent", "feed@9.9.9 and feed@1.0.1" in why and len(core.batches) == before, why)
got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample") + ["feed@1.0.1"], {"holder": "op", "log": False})
check("--land of both: Feed first", got[-1]["ok"] and [l["package"] for l in got[:-1]] == ["feed", "sample"] and sample_lands(core), got)

# a ring: Feed refers to Sample's Story and Sample to Feed's Parcel, neither in the other's uses. In one run neither holds the other up
RING = [UP, PARCEL, ('body={"kind": "Item", "uid"', 'body={"kind": "Story", "uid"')]
ring = with_text(feed=RING, sample=NAMES_IT)
core = killed(["feed", "sample"], feed=RING, sample=NAMES_IT); before = len(core.batches)
for alone, other in (("feed", "Sample"), ("sample", "Feed")):
    lines, done, nothing = tried(core, [alone], ring)
    check("a ring, both written and not landed: %s alone is refused, names %s" % (alone, other), not done["ok"] and nothing and "finish %s first" % other in lines[0]["refused"]
          and "they need each other, so both at once: pkg install --land %s@" % other.lower() in lines[0]["refused"] and " %s@" % alone in lines[0]["refused"], lines)
lines, done, _ = tried(core, ["platforms"], ring)
check("  a package neither has to do with still installs", done["ok"] and (ALL_ID, setup_of("platforms"), 110) in core.links, (lines, done))
got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample") + ["feed@1.0.1"], {"holder": "op", "log": False})
check("  --land of both finishes both", got[-1]["ok"] and len(got) == 3 and sample_lands(core) and all(l["landed"] for l in got[:-1]), got)
check("  an install of both finishes both", tried(killed(["feed", "sample"], feed=RING, sample=NAMES_IT), ["feed", "sample"], ring)[1]["ok"])
for how in ("install", "--land"):                       # its second landing fails: the first is in, and names what is not there
    core = killed(["feed", "sample"], feed=RING, sample=NAMES_IT, core=type("DiesBound", (Dies, Bound), {"call": lambda self, tool, a: (Dies.call if self.at is not None else Bound.call)(self, tool, a)})())
    core.slow = {SETUP: 9}
    if how == "install":
        before = set(core.links)
        try:
            all_at_once(core, ["feed", "sample"], SOURCES=ring)
            refused = False
        except wire.Refused as exc:
            refused = wire.bound(exc)
        check("both landings of a cycle roll back on a bound", refused and core.links == before)
        core.slow = {}
        check("the cycle lands together on retry", all_at_once(core, ["feed", "sample"], SOURCES=ring)[1]["ok"] and sample_lands(core))
        continue
    got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample") + ["feed@1.0.1"], {"holder": "op", "log": False})
    done = got[-1]
    check("a ring, its second landing fails (%s): the run fails and names both" % how, not done["ok"] and "sample: " in done["refused"]
          and "feed is landed and needs it (kind Story)" in done["refused"], done)
    later = with_text(feed=RING + [('"Feed", "1.0.1"', '"Feed", "1.0.2"')], sample=NAMES_IT)
    lines, done, nothing = tried(core, ["feed"], later)
    check("  the next install of one that needs the second is refused until it is landed", not done["ok"] and nothing and "finish Sample first" in lines[0]["refused"], lines)
    core.slow = {}
    check("  and goes in once it is", hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "op", "log": False})[-1]["ok"] and tried(core, ["feed"], later)[1]["ok"])
uses_of, needs = {"c": {"x"}, "x": {"b"}}, {"a": {"c": ["k"]}, "b": {"c": ["k"]}, "d": {"e": ["k"]}, "e": {"d": ["k"]}}
check("landings follow uses first, then what is referred to where that makes no circle, the same whatever order they are named in",
      all(hot.landing_order(list(names), uses_of, needs) == ["b", "c", "a", "d", "e"] for names in itertools.permutations("abcde")))

# the same ring, killed after the first of its two landings: one ordinary install of both repairs it, in the same order every time
for named in (["feed", "sample"], ["sample", "feed"]):
    core = killed(["feed", "sample"], at=1, feed=RING, sample=NAMES_IT); before = len(core.batches)
    check("a ring killed after its first landing (%s): Feed is landed, Sample not; Feed alone waits for Sample" % "+".join(named), not sample_lands(core)
          and (ALL_ID, wire.key_id(CALLER, "setup:feed/1.0.1"), 110) in core.links
          and "finish Sample first" in tried(core, ["feed"], with_text(feed=RING + [('"Feed", "1.0.1"', '"Feed", "1.0.2"')], sample=NAMES_IT))[0][0]["refused"])
    lines, done, _ = tried(core, named, ring)
    check("  one ordinary install of both repairs it with the one landing left", done["ok"] and sample_lands(core) and core.batches[before:] == [2]
          and [l["package"] for l in lines] == ["feed", "sample"], (lines, done))

chain = lambda name, *needs: {"ops": [{"op": "link", "kind": 110}], "report": {"package": name},
                              "unfinished": [{"package": n, "version": "1.0.0", "names": ["kind X"]} for n in needs]}
got = hot.held_up({"a": chain("A", "B"), "b": chain("B", "C"), "c": chain("C", "Gone"), "d": chain("D", "E"), "e": chain("E", "D")})
check("--land: one that waits for a package not in the run holds up those that need it, on and on; a ring in the run lands", set(got) == {"a", "b", "c"}
      and "finish B first" in got["a"], got)

# a name nobody declares: the known ones are said, a new one is refused
known = json.load(open(install_mod.UNOWNED))
lost = with_text(sample=adds(SHELF + RUNS % ("Shelf", "Ghost", "Shelf", "Tick")))
core = Core(); base_shell(core); lines, done, nothing = tried(core, ["sample"], lost)
check("a new reference nobody declares: refused, nothing written", not done["ok"] and nothing and lines[0].get("no_owner") == ["kind Ghost"] and "kind Ghost" in lines[0]["refused"], lines)
lines, done, nothing = tried(core, ["sample"], lost, land=False)
check("  with --no-land too", not done["ok"] and nothing and "kind Ghost" in lines[0]["refused"], lines)
real_list, (handle, listed_at) = install_mod.UNOWNED, tempfile.mkstemp(suffix=".json")
os.close(handle)
def on_the_list(**names):
    with open(listed_at, "w") as f:
        json.dump(names, f)
install_mod.UNOWNED = listed_at
try:
    on_the_list(feed=["kind Ghost"])
    lines, done, nothing = tried(core, ["sample"], lost)
    check("  on another package's known list: refused all the same", not done["ok"] and nothing and "kind Ghost" in lines[0]["refused"], lines)
    on_the_list(sample=["kind Ghost"])
    lines, done, _ = tried(core, ["sample"], lost, land=False)
    check("  on its own: said, and it is written", done["ok"] and not sample_lands(core) and lines[0]["no_owner"] == ["kind Ghost"], lines)
    on_the_list()                                       # as if written before an install asked who declares a name
    before = len(core.batches)
    got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "op", "log": False})
    check("  --land of one that is written: refused for the same name, nothing sent", not got[-1]["ok"] and got[0].get("no_owner") == ["kind Ghost"]
          and "kind Ghost" in got[0]["refused"] and len(core.batches) == before and not sample_lands(core), got)
    on_the_list(sample=["kind Ghost"])
    got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "op", "log": False})
    check("  --land with the name on its own list: it lands", got[-1]["ok"] and sample_lands(core) and got[0].get("no_owner") == ["kind Ghost"], got)
finally:
    install_mod.UNOWNED = real_list
    os.remove(listed_at)
core = Core(); base_shell(core); lines, done, _ = tried(core, ["sample"], with_text(sample=NAMES_IT, feed=[UP, PARCEL]))
check("a name of a package in the tree that this brain does not have: said as not installed here, and it lands", done["ok"] and not lines[0].get("no_owner")
      and lines[0]["absent"] == ["kind Parcel of feed: not installed here"] and done.get("absent") == ["sample: kind Parcel of feed: not installed here"], lines)

# a name only a newer version of an installed package declares: let through, and said, in the summary too
RIGHT = 'class Right(Declaration):\n    """a right on what Feed gives each account"""\n    key = "account.right:parcels:@seed:operator:group"\n    value = {"kind": "see"}'
for label, feed, sample, says in (
        ("an account key", [UP] + KEY, adds(RIGHT), "Feed declares account key parcels from 1.0.1 in the tree; 1.0.0 is installed here"),
        ("a kind", [UP, PARCEL], NAMES_IT, "Feed declares kind Parcel from 1.0.1 in the tree; 1.0.0 is installed here"),
        ("a record under its folder's name", [UP, IMPORTS, CLASS('class Crew(Group):\n    """who runs the feed"""\n    name = "Crew"')],
         adds(SHELF + (RUNS % ("Shelf", "Story", "Shelf", "Tick")).replace('seed("operator:group")', 'seed("group:feed/crew")')), "Feed declares record group:feed/crew from 1.0.1 in the tree; 1.0.0 is installed here")):
    core = Core(); all_at_once(core, ["base", "shell", "feed"])
    sources = with_text(feed=feed, sample=sample)
    lines, done, _ = tried(core, ["sample"], sources)
    check("%s only the tree's newer Feed declares: it lands, both versions are said, in the summary too" % label, done["ok"] and sample_lands(core)
          and lines[0].get("absent") == [says] and done.get("absent") == ["sample: " + says], (lines, done))
    core = Core(); all_at_once(core, ["base", "shell", "feed"])
    for named in (["feed", "sample"], ["sample"]):
        lines, done, _ = tried(core, named, sources)
        check("  %s: Sample misses nothing" % ("the same run installs that Feed" if len(named) > 1 else "and once it is here"), done["ok"] and "absent" not in lines[-1]
              and not any(a.startswith("sample: ") for a in done.get("absent", ())), (lines, done))
core = Core(); base_shell(core); lines, done, _ = tried(core, ["feed", "sample"], ring)
check("a ring that one run installs: what the later one brings is not absent for the first", done["ok"] and not any("ample" in a for a in done.get("absent", ())), done)

# someone's half-written folder beside a run that lands two others
def beside(name):
    return {"package.py": b"from pkg import Pack\nclass Half(" } if name == "half" else SOURCES(name)
beside.names = lambda: sorted(list(SOURCES.names()) + ["half"])
core = Core(); base_shell(core)
lines, done, _ = tried(core, ["feed", "sample"], beside)
check("a half-written folder beside a run that lands two others: both land, Feed first", done["ok"] and done["landings"] == 2 and sample_lands(core) and [l["package"] for l in lines] == ["feed", "sample"], (lines, done))
core = Core(); base_shell(core)
check("  and beside one that looks for who declares a name", tried(core, ["sample"], beside)[1]["ok"]
      and install_mod.folder_names(beside)["half"] == (set(), None) and not any(folder == "half" for folder, _ in install_mod.DECLARED))

# the same from folders on disk, in a git tree: reading a broken folder's files already loads its package.py. Feed names a kind that is
# not on this brain, so each way here looks through the whole tree for its owner
disk_root = tempfile.mkdtemp()
try:
    for folder in WHERE.values():
        shutil.copytree(folder, os.path.join(disk_root, os.path.basename(folder)), ignore=shutil.ignore_patterns("tests", "__pycache__"))
    for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t.test", "commit", "-q", "-m", "t"]):
        subprocess.run(["git", "-C", disk_root] + command, check=True)
    opts = {"holder": "t", "git": False, "log": False, "tests": False, "recheck": False, "seed": True}

    def in_one_run(core):
        sources, where, B = from_disk(disk_root), folders(disk_root), wire.LiveBrain(core).warm()
        todo = hot.order(["feed", "sample"], B, sources, where)
        lines, done = hot.combined(core, (disk_root,), todo, dict(opts), B, hot.live_sources(sources, where, {n for n, _ in todo}), where)
        return lines + [done]

    def by_land(core):
        all_at_once(core, ["feed", "sample"], land=False)
        return hot.land_installed(core, (disk_root,), at_version("feed", "sample"), {"holder": "op", "log": False})
    edited_one = os.path.join(disk_root, os.path.basename(WHERE["platforms"]), "package.py")
    for label, broken in (("a new one", os.path.join(disk_root, "half", "package.py")), ("a committed one being edited", edited_one)):
        os.makedirs(os.path.dirname(broken), exist_ok=True)
        with open(broken, "w") as f:
            f.write("from pkg import Pack\nclass Half(")
        for how, go in (("in one run", in_one_run), ("one by one", lambda core: hot.run(core, (disk_root,), ["feed", "sample"], dict(opts))), ("--land", by_land)):
            core = Core(); base_shell(core)
            try: got = go(core)
            except hot.Refused as e: got = [{"ok": False, "refused": str(e)}]
            check("a half-written folder on disk, %s, beside Feed and Sample %s: both land" % (label, how), all(l.get("ok") for l in got) and sample_lands(core)
                  and (ALL_ID, setup_of("feed"), 110) in core.links, got)
        if broken != edited_one:
            shutil.rmtree(os.path.dirname(broken))
finally:
    shutil.rmtree(disk_root)

three = lambda: (lambda core: (all_at_once(core, ["base", "shell", "feed"]), core)[1])(Core())
# a declared key is one package's: the core lands one setup a key, so the second one is refused before its records are written
SAME_KEY = adds(KEY[1][1].split("\n\n\n# ── Behaviour")[0])
core = Core(); base_shell(core); lines, done, nothing = tried(core, ["feed", "sample"], with_text(feed=[UP] + KEY, sample=SAME_KEY))
check("two packages of one run with the same account.new key: refused in the plan, nothing written, both named", not done["ok"] and nothing
      and "Sample declares account.new:parcels, which Feed 1.0.1 declares already" in lines[1]["refused"], (lines, done))
core = killed(["feed"], feed=[UP] + KEY); lines, done, nothing = tried(core, ["sample"], with_text(feed=[UP] + KEY, sample=SAME_KEY))
check("  with the other one written before: the same", not done["ok"] and nothing and "which Feed 1.0.1 declares already" in lines[0]["refused"], (lines, done))
check("  its own key in its own next version is no other's", tried(core, ["feed"], with_text(feed=[('"Feed", "1.0.0"', '"Feed", "1.0.2"')] + KEY))[1]["ok"])
core = killed(["feed"], feed=[UP] + KEY); core.ended.add(wire.key_id(CALLER, "setup:feed/1.0.1"))
check("  nor is one whose package's Setup has ended", tried(core, ["sample"], with_text(feed=[UP] + KEY, sample=SAME_KEY))[1]["ok"])

core = Core(); base_shell(core); lines, done, nothing = tried(core, ["feed", "sample"], with_text(feed=[UP] + KEY + [("# ── Behaviour ─", RIGHT + "\n\n\n# ── Behaviour ─")], sample=adds(RIGHT)))
check("  a key of another sort, account.right: the same", not done["ok"] and nothing and "Sample declares account.right:parcels:" in lines[1]["refused"]
      and "which Feed 1.0.1 declares already" in lines[1]["refused"], (lines, done))

# a key moves from one package to another in one run: the giver lands first, whatever the letters or the uses say
GIVES = [('"Sample", "1.0.0"', '"Sample", "1.0.1"')]
for label, more in (("by letters Feed is first", []), ("Sample uses Feed", USES_IT)):
    for how in ("one run", "--land"):
        core = Core(); base_shell(core); first = tried(core, ["sample"], with_text(sample=SAME_KEY))[1]["ok"]
        assert first and tried(core, ["feed"], SOURCES)[1]["ok"]
        sources, sample_101 = with_text(feed=[UP] + KEY, sample=GIVES + more), wire.key_id(CALLER, "setup:sample/1.0.1")
        real_order, hot.order = hot.order, lambda *a: [("sample", "named"), ("feed", "named")]      # planned giver first: the other way the plan refuses
        try: lines, done, _ = tried(core, ["sample", "feed"], sources, land=how == "one run")
        finally: hot.order = real_order
        if how == "--land":
            got = hot.land_installed(core, (PACKAGES, SAMPLES), ["feed@1.0.1", "sample@1.0.1"], {"holder": "op", "log": False}); done = got[-1]
        check("a key that moves from Sample to Feed (%s), %s: Sample lands first, then Feed" % (label, how), done["ok"] and (ALL_ID, sample_101, 110) in core.links
              and (ALL_ID, wire.key_id(CALLER, "setup:feed/1.0.1"), 110) in core.links, (lines, done))
core = Core(); base_shell(core); tried(core, ["feed"], SOURCES)
sources = with_text(sample=[SAMPLE_IMPORTS, (SAMPLE_END, "\n\n" + KEY[1][1].split("\n\n\n# ── Behaviour")[0] + "\n\n\n" + RIGHT + "\n" + SAMPLE_END)])
assert tried(core, ["sample"], sources)[1]["ok"]
lines, done, nothing = tried(core, ["sample"], with_text(sample=GIVES + adds(RIGHT)))
check("a key that its own older version declared and this one dropped, still referred to: declared by nobody, refused", not done["ok"] and nothing
      and lines[0].get("no_owner") == ["account key parcels"], (lines, done))

# --no-land of several that are written: the second one's plan asks what is filed in the first one's Setup, which is only planned yet
for label, core, sources in (("new", Core(), SOURCES), ("the first one a new version", three(), with_text(feed=[UP, PARCEL], sample=USES_IT))):
    if label == "new": base_shell(core)
    lines, done, _ = tried(core, ["feed", "sample"], sources, land=False)
    check("--no-land of two, %s: both written, none landed" % label, done["ok"] and not sample_lands(core) and all(l["ok"] for l in lines)
          and core.records.get(wire.key_id(CALLER, "installed:sample")) is not None, (lines, done))

# what a run lands first, by what is referred to alone: Feed refers to Sample's Story, no uses line, and Feed is first in every other order
core = killed(["feed", "sample"], at=1, feed=[UP, RING[2]])
check("a package lands after the one it refers to, with no uses line", sample_lands(core) and (ALL_ID, wire.key_id(CALLER, "setup:feed/1.0.1"), 110) not in core.links)
core = killed(["feed"], feed=[UP, PARCEL])
lines, done, _ = tried(core, ["sample"], with_text(feed=[UP, PARCEL], sample=NAMES_IT), land=False)
check("--no-land of one that needs a package not landed: written, and said; its landing is what waits", done["ok"] and not sample_lands(core) and lines[0]["unfinished"][0]["package"] == "Feed"
      and core.records.get(wire.key_id(CALLER, "installed:sample")) is not None, (lines, done))

# what is let through is said exactly
def in_feed(slug): return adds(SHELF + (RUNS % ("Shelf", "Story", "Shelf", "Tick")).replace('seed("operator:group")', 'seed("group:feed/%s")' % slug))
def no_feed(name): return None if name == "feed" else with_text(sample=in_feed("crew"))(name)
no_feed.names = lambda: [n for n in SOURCES.names() if n != "feed"]
for label, core, names, sources, says in (
        ("a record of a package that is here, without it, and not in the tree", three(), ["sample"], no_feed, "record group:feed/crew: no such record of its package here"),
        ("a record that a package of the same run does not make", Core(), ["base", "shell", "feed", "sample"], with_text(sample=in_feed("crew")),
         "record group:feed/crew: feed, which this run installs, does not make it")):
    lines, done, _ = tried(core, names, sources)
    check("%s: let through, and said" % label, done["ok"] and lines[-1].get("absent") == [says] and "sample: " + says in done["absent"], (lines[-1], done))
core = Core(); all_at_once(core, ["base", "shell", "feed"], SOURCES=with_text(feed=[('"Feed", "1.0.0"', '"Feed", "1.0.2"')]))
lines, done, _ = tried(core, ["sample"], with_text(feed=[UP, PARCEL], sample=NAMES_IT))
check("a name the tree's older version declares and the newer one here does not: said so", done["ok"]
      and lines[0].get("absent") == ["Feed declares kind Parcel in the tree's 1.0.1; 1.0.2, installed here, does not"], lines)
B, me = wire.LiveBrain(three()).warm(), {("identity", "automations:sample"), ("record", "automations:sample")}
asks = lambda *named: (lambda nobody, absent: (nobody, sorted(why for _, why in absent.values())))(*install_mod.owners(B, dict.fromkeys(named), me, SOURCES))
check("the identity of a package here that has no automations: said; one that has them: not", asks(("identity", "automations:shell"), ("identity", "automations:feed"))
      == ([], ["identity automations:shell: no such record of Shell %s here" % hot.load("shell", SOURCES("shell")).line["version"]]), asks(("identity", "automations:shell"), ("identity", "automations:feed")))
check("its own record that this release does not make (an automation it holds back): said as that", asks(("record", "automation:sample/held"))
      == ([], ["record automation:sample/held: this release does not make it"]), asks(("record", "automation:sample/held")))
core = killed(["feed"], feed=[UP, PARCEL]); core.ended.add(wire.key_id(CALLER, "setup:feed/1.0.1"))
lines, done, _ = tried(core, ["sample"], with_text(sample=NAMES_IT, feed=[UP, PARCEL]))
check("a name of a package whose Setup has ended: not there, said so, and it holds nothing up", done["ok"] and lines[0].get("absent") == ["kind Parcel of Feed: its Setup has ended"]
      and not lines[0].get("unfinished"), lines)

hot.check_served = real_served

# the one-package path: a failed landing is said as one, and the next install of it lands it
core = NoLanding(); base_shell(core); core.down = True
opts = {"holder": "t", "git": False, "log": False, "tests": False, "recheck": False, "seed": True}
got = hot.run(core, (PACKAGES, SAMPLES), ["sample"], opts)
check("one package, its landing failed: not ok, written, not landed, whole; exit 1", got[0]["ok"] is False and got[0]["landed"] is False and got[0]["whole"] is True
      and got[0]["refused"].startswith("written, not landed") and hot.exit_code(got) == 1, got)
core.down, before = False, len(core.batches)
got = hot.run(core, (PACKAGES, SAMPLES), ["sample"], opts)
check("  installed again: its landing alone", got[0]["ok"] and got[0]["state"] == "unlanded" and core.batches[before:] == [2] and landed_now(core), got)
# --land: another version than the brain's, none named, another seat's package: refused before anything is sent
core = Bound(); base_shell(core); all_at_once(core, ["feed"]); core.slow = {SETUP: 2}; all_at_once(core, ["sample"]); core.slow, before = {}, len(core.batches)
for asked, why in (("sample@9.9.9", "asked to land sample 9.9.9"), ("sample", "no version named")):
    got = hot.land_installed(core, (PACKAGES, SAMPLES), [asked], {"holder": "op", "log": False})
    check("--land %s: refused, nothing sent" % asked, not got[-1]["ok"] and why in got[0]["refused"] and len(core.batches) == before and not landed_now(core), got)
tmp, was = tempfile.mkdtemp(), os.environ.get("VEXA_PKG_RUN")
os.environ["VEXA_PKG_RUN"] = tmp
try:
    with open(os.path.join(tmp, "hot-owners.txt"), "w") as f:
        f.write("Sample s1\n")
    got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "s2"})
    check("--land of another seat's package: refused, its owner named, nothing sent", not got[-1]["ok"] and "owned by s1" in got[0]["refused"] and len(core.batches) == before, got)
    got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "s1"})
    check("  by its owner: landed", got[-1]["ok"] and landed_now(core), got)
    os.remove(os.path.join(tmp, "hot-owners.txt"))
    os.mkdir(os.path.join(tmp, "hot-owners.txt"))
    try: hot.land_installed(core, (PACKAGES, SAMPLES), at_version("sample"), {"holder": "s1"}); why = ""
    except hot.Refused as e: why = str(e)
    check("  an owners file that cannot be read: refused, as an install is", "owners file" in why, why)
finally:
    os.environ.pop("VEXA_PKG_RUN") if was is None else os.environ.__setitem__("VEXA_PKG_RUN", was)
    shutil.rmtree(tmp)

# --land orders by what the installed releases use, not by the files in the folder
core = Dies(); core.at = 0; real_served, hot.check_served = hot.check_served, lambda origin, files: {"differ": []}
try: all_at_once(core, FOUR)
except KeyboardInterrupt: pass
core.at, hot.check_served = None, real_served
rel = core.records[wire.key_id(CALLER, "release:Feed@1.0.0")]
rel["body"] = json.dumps(dict(json.loads(rel["body"]), uses={"Shell": "^2.0"}))       # the installed Feed uses Shell; the folder's does not
got = hot.land_installed(core, (PACKAGES, SAMPLES), at_version("base", "feed", "shell"), {"holder": "op", "log": False})
check("--land: in the order the installed releases use each other", got[-1]["ok"] and [l["package"] for l in got[:-1]] == ["base", "shell", "feed"], got)


# the sign-in ends in the middle of a run (a 401: wire.rpc raises SystemExit): what is written is said, no line is lost
class Ends(Core):
    """401 from landing number `at` on, or (read) from the first read after a landing on"""
    at, read, over, done = None, False, False, 0

    def call(self, tool, a):
        lands = tool == "batch" and not a.get("dry_run") and any(op.get("kind") == 110 for op in a["ops"])
        if self.at is not None and not self.read and lands and self.done >= self.at:
            self.over = True
        if self.over:
            raise SystemExit("the brain refused the sign-in (401): run signin again")
        answer = Core.call(self, tool, a)
        self.done += lands
        if self.at is not None and self.read and lands and self.done > self.at:
            self.over = True
        return answer


for read in (False, True):
    core = Ends(); base_shell(core); core.done, core.at, core.read = 0, 0, read
    try: lines, done = all_at_once(core, ["feed", "sample"]); lost = None
    except SystemExit as e: lines, done, lost = [], {}, e
    if not read:
        check("401 before the atomic batch keeps both packages out", lost is not None and not core.done)
        continue
    check("a 401 %s: every package's line and the summary are there, and say it is written" % ("at the read-back" if read else "at the second landing"), lost is None and [l["package"] for l in lines] == ["feed", "sample"]
          and not done["ok"] and done["refused"].startswith("written, not read back" if read else "written, not landed") and all(l["ok"] is False for l in lines)
          and (read or (lines[1]["landed"] is False and "401" in done["refused"])) and hot.exit_code(lines + [done]) == 1, (lost, lines, done))
hot.LAND_WAIT = real_wait

# ── the operator's words: stops_sha256 and --accept-stops ───────────────────────────────────────────────────────────────────

a, b = ["ends x1", "removes Thing fields b", "runs fill over existing records ({\"kind\": \"Thing\"})"], None
b = list(reversed(a))
check("stops_sha256: the same list in any order, the same hash; sorted, one per line, utf-8",
      hot.stops_sha256(a) == hot.stops_sha256(b) == __import__("hashlib").sha256("\n".join(sorted(a)).encode("utf-8")).hexdigest())
check("stops_sha256: one more, one less or a changed text: another hash; none: None",
      len({hot.stops_sha256(a), hot.stops_sha256(a + ["ends x2"]), hot.stops_sha256(a[:2]), hot.stops_sha256(a[:2] + ["ends x9"])}) == 4
      and hot.stops_sha256([]) is None)


class Recording(Core):
    """the Core, keeping every batch's ops"""
    def __init__(self):
        Core.__init__(self)
        self.sent = []

    def call(self, tool, a):
        if tool == "batch":
            self.sent.append(a)
        return Core.call(self, tool, a)


WORDS = {"feed": ["retires automation:hook-1", "runs sweep over existing records ({\"kind\": \"Thing\"})"],
         "sample": ["ends 00000000-0000-4000-8000-000000000001"]}


def with_words(words):
    real_words = hot.needs_words
    hot.needs_words = lambda planned, B, accept=(), **kw: list(words.get(planned["report"]["package"].lower(), [])) + real_words(planned, B, accept, **kw)
    return real_words


YES = "operator approved in ticket T-7 at 2026-12-13T21:58Z"


def all_words(words, accept_stops=(), dry_run=False, accept=(), said_at=YES):
    core = Recording()
    base_shell(core)
    before, held = len(core.sent), dict(core.records)
    real_words = with_words(words)
    try:
        B = wire.LiveBrain(core).warm()
        todo = hot.order(["feed", "sample"], B, SOURCES, WHERE)
        opts = {"holder": "op-session", "git": False, "log": False, "tests": False, "dry_run": dry_run, "accept_stops": accept_stops, "words": said_at,
                "accept": accept}
        lines, done = hot.combined(core, (PACKAGES, SAMPLES), todo, opts, B, hot.live_sources(SOURCES, WHERE, {n for n, _ in todo}), WHERE)
    finally:
        hot.needs_words = real_words
    return core, core.sent[before:], held, lines, done


core, sent, held, lines, done = all_words(WORDS, dry_run=True)
binds = {l["package"]: l["stops_binds"] for l in lines}
said = sorted(["feed: " + w for w in [binds["feed"]] + WORDS["feed"]] + ["sample: " + w for w in [binds["sample"]] + WORDS["sample"]])
H = hot.stops_sha256(said)
check("--all stopped dry run: nothing sent, the summary names every stop, each package's plan binding, and their stops_sha256",
      sent == [] and not done["ok"] and done["stops_sha256"] == H and done["needs_words"] == said and set(said) <= set(done["stops"])
      and all(b.startswith("plan ") and " digest " in b and " ops " in b for b in binds.values()), done)
check("--all stopped dry run: each package's line its own stops and stops_sha256 (binding included), in its refusal too",
      all(l["stops_sha256"] == hot.stops_sha256([l["stops_binds"]] + WORDS[l["package"]]) and l["stops"] == WORDS[l["package"]]
          and l["stops_sha256"] in l["refused"] for l in lines), lines)
check("stops_sha256 is not the texts' alone: the same texts with no plan binding hash otherwise",
      H != hot.stops_sha256(sorted(["feed: " + w for w in WORDS["feed"]] + ["sample: " + w for w in WORDS["sample"]])))
check("--all stopped dry run: exit 1", hot.exit_code(lines + [done]) == 1)

core, sent, held, lines, done = all_words(WORDS, accept_stops=(H,), dry_run=True)
check("--all --accept-stops <that hash> --dry-run: proceeds as one dry batch, ok, exit 0",
      len(sent) == 1 and sent[0].get("dry_run") and done["ok"] and done["stops_accepted"] == H and hot.exit_code(lines + [done]) == 0, done)

core, sent, held, lines, done = all_words(WORDS, accept_stops=(H,))
facts = [op["body"] for a in sent for op in a["ops"] if op.get("op") == "fact" and isinstance(op.get("body"), dict)
         and op["body"].get("kind") == "package_installed"]
check("--all --accept-stops <that hash>: the same plan writes", done["ok"] and done["batches"] >= 1
      and core.records.get(wire.key_id(CALLER, "installed:sample")) is not None, done)
check("--all --accept-stops: each package_installed fact keeps the accepted hash, its stops and who accepted",
      len(facts) == 2 and all(f["stops_accepted"]["sha256"] == H and f["stops_accepted"]["words"] == YES and f["stops_accepted"]["run_by"] == "op-session"
                              and f["stops_accepted"]["stops"] == sorted(WORDS[f["package"].lower()])
                              and f["stops_accepted"]["binds"] == binds[f["package"].lower()]
                              and f["stops_accepted"]["batch_stops"] == said for f in facts), facts)

for label, words in (("one more", dict(WORDS, sample=WORDS["sample"] + ["ends 00000000-0000-4000-8000-000000000002"])),
                     ("one less", dict(WORDS, sample=[])),
                     ("a changed text", dict(WORDS, feed=["retires automation:hook-2", WORDS["feed"][1]]))):
    core, sent, held, lines, done = all_words(words, accept_stops=(H,))
    new = done.get("stops_sha256")
    check("--all --accept-stops, %s: refused «the stops changed since the operator accepted them: <new hash>», nothing written" % label,
          sent == [] and core.records == held and not done["ok"] and new != H
          and done["stops"][0] == "the stops changed since the operator accepted them: %s" % new, done)

MISFIT = "--accept-misfits Thing: makes records read-only past the gate"   # as needs_words says it (a stand-in core: no Types)
core, sent, held, lines, done = all_words(dict(WORDS, feed=[MISFIT] + WORDS["feed"]), accept_stops=(H,))
check("--all: --accept-stops never covers --accept-misfits", sent == [] and not done["ok"]
      and any("--accept-misfits Thing" in s for s in done["stops"]), done)


def named(words, accept_stops=(), dry_run=False, name="feed", said_at=YES):
    core = Recording()
    base_shell(core)
    before = len(core.sent)
    real_words = with_words(words)
    from pkg.install import release_state as state
    try:
        B = wire.LiveBrain(core).warm()
        line = {"at": "t", "package": name, "why": "named", "holder": "op-session"}
        opts = {"git": False, "log": False, "dry_run": dry_run, "accept_stops": accept_stops, "words": said_at}
        try:
            done = hot.one(core, (PACKAGES, SAMPLES), name, line, opts, B, hot.live_sources(SOURCES, WHERE, {name}), WHERE, install_one, state)
        except (hot.Refused, wire.Refused) as e:
            done = dict(line, ok=False, refused=str(e))
    finally:
        hot.needs_words = real_words
    return core, core.sent[before:], done


core, sent, line = named({}, dry_run=True)
check("named, a clean dry run of a new version: ok True, exit 0 (not None, not 1)",
      line["ok"] is True and line["write"]["dry_run"] and hot.exit_code([line]) == 0 and len(sent) == 1 and sent[0]["dry_run"], line)
created = line["plan"].get("created") or []
check("named dry run: created is the list of keys (automation:… readable), with created_count",
      isinstance(created, list) and created and all(isinstance(k, str) for k in created) and line["plan"]["created_count"] == len(created)
      and any(k.startswith(("automation:", "release:", "installed:", "setup:", "kind:")) for k in created), line["plan"])
check("hot.listed: a list capped at 200, its count beside; a number kept",
      hot.listed({"created": ["k%d" % i for i in range(450)], "unchanged": 3}) ==
      {"created": ["k%d" % i for i in range(200)], "created_count": 450, "unchanged": 3})

core, sent, line = named(WORDS, dry_run=True)
F = line["stops_sha256"]
FB = line["stops_binds"]
check("named, stopped dry run: its line names the stops and stops_sha256, the refusal too; nothing sent; exit 1",
      line["ok"] is False and F == hot.stops_sha256([FB] + WORDS["feed"]) and line["stops"] == WORDS["feed"] and F in line["refused"]
      and "needs the operator's words" in line["refused"] and sent == [] and hot.exit_code([line]) == 1, line)
core, sent, line = named(WORDS, accept_stops=(F,))
facts = [op["body"] for a in sent for op in a["ops"] if op.get("op") == "fact" and isinstance(op.get("body"), dict)
         and op["body"].get("kind") == "package_installed"]
check("named --accept-stops <its hash>: the same plan writes, ok",
      line["ok"] is True and line.get("stops_accepted") == F and core.records.get(wire.key_id(CALLER, "installed:feed")) is not None, line)
check("named --accept-stops: the package_installed fact keeps hash, list and who accepted",
      len(facts) == 1 and facts[0]["stops_accepted"] == {"sha256": F, "binds": FB, "stops": sorted(WORDS["feed"]), "words": YES,
                                                    "run_by": "op-session"}, facts)
core, sent, line = named(dict(WORDS, feed=WORDS["feed"] + ["ends x3"]), accept_stops=(F,))
check("named --accept-stops, the stops changed: refused with the new hash, nothing written",
      line["ok"] is False and sent == [] and
      "the stops changed since the operator accepted them: %s" % hot.stops_sha256([FB] + WORDS["feed"] + ["ends x3"]) in line["refused"], line)

# security's case: the SAME stop texts over ANOTHER plan (a sweep's steps changed, another record made substrate): refused
real_plan = hot.binding
def other_plan(planned):
    planned = dict(planned, ops=planned["ops"] + [{"op": "end", "id": "00000000-0000-4000-8000-00000000000f", "reason": "retired"}])
    return real_plan(planned)
hot.binding = other_plan
try:
    core, sent, line = named(WORDS, accept_stops=(F,))
finally:
    hot.binding = real_plan
check("named --accept-stops: the same stop texts over another plan (one more op) refuse «the stops changed», nothing written",
      line["ok"] is False and sent == [] and line["stops"] == WORDS["feed"] and line["stops_sha256"] != F
      and "the stops changed since the operator accepted them: %s" % line["stops_sha256"] in line["refused"], line)
plan_a = {"report": {"package": "Feed", "version": "1.0.0", "digest": "d1"}, "ops": [{"op": "node", "key": "automation:x", "body": "{\"steps\": [\"tag\"]}"}]}
plan_b = {"report": {"package": "Feed", "version": "1.0.0", "digest": "d2"}, "ops": [{"op": "node", "key": "automation:x", "body": "{\"steps\": [\"end\"]}"}]}
check("binding: another digest or other ops (a sweep's steps tag -> end) is another line, so another hash",
      len({hot.binding(plan_a), hot.binding(plan_b), hot.binding(dict(plan_a, ops=plan_b["ops"])), hot.binding(dict(plan_b, ops=plan_a["ops"]))}) == 4)
check("accepted_for: «pkg=H» binds H to that package only; a bare H to any (its lines name package@version)",
      hot.accepted_for({"feed=h1", "h2", "sample=h3"}, "feed") == {"h1", "h2"} and hot.accepted_for({"feed=h1"}, "sample") == set()
      and hot.accepted_for({"feed=h1", "h2"}, None) == {"h2"})
core, sent, line = named(WORDS, accept_stops=("sample=" + F,))
check("named: a hash given for another package (sample=H) does not let feed through", line["ok"] is False and sent == [], line)
core, sent, line = named(WORDS, accept_stops=("feed=" + F,))
check("named: feed=H lets feed through", line["ok"] is True, line)
core, sent, line = named(dict(WORDS, feed=[MISFIT] + WORDS["feed"]), accept_stops=(F,))
check("named: --accept-stops never covers --accept-misfits, even with the hash of the rest",
      line["ok"] is False and sent == [] and "--accept-misfits Thing" in line["refused"]
      and "--accept-stops never covers --accept-misfits" in line["refused"], line)
check("parse: --accept-stops takes its hash", hot.parse(["--accept-stops", F, "--dry-run", "feed"]) == ({"--accept-stops": F, "--dry-run": True}, ["feed"]))

# ── the stand seed (everything(), no git): the Shell's crawl and sweeps over an empty brain ────────────────────────────────

from pkg.install import release_state as state_of
def shell_line(opts):
    fresh = FakeBrain()
    install(fresh, "base")
    return hot.prepare("shell", {"at": "t", "package": "shell", "why": "named", "holder": "t"}, dict(opts, log=False), fresh,
                       SOURCES, WHERE, state_of)[0]
check("Shell: the stand seed (git False) installs a changed Shell with no crawl",
      not shell_line({"git": False, "seed": True}).get("refused"), shell_line({"git": False, "seed": True}))
real_check, real_tree = hot.source.packages_only, hot.tree_state     # the boundary and the tree: source_test.py's; here, a tree that passes
hot.source.packages_only, hot.tree_state = (lambda *a, **k: None), (lambda *a, **k: {"git": False})
try:
    hot_shell = shell_line({"git": True})
finally:
    hot.source.packages_only, hot.tree_state = real_check, real_tree
check("Shell: a hot install from a tree (git, every `pkg install`) needs no crawl",
      not hot_shell.get("refused"), hot_shell)

empty = FakeBrain()
sweep = {"ops": [{"op": "node", "key": "automation:link-people", "body": json.dumps(
    {"kind": "Automation", "name": "link people", "trigger": {"every": 60, "for_each": {"kind": "Person"}}, "steps": [1]})}], "report": {}}
check("sweep over a kind with no record, stand seed: no stop", hot.needs_words(sweep, empty, empty_sweeps=True) == [])
check("sweep over a kind with no record, `pkg install` (no empty_sweeps): still stops", len(hot.needs_words(sweep, empty)) == 1)
held = FakeBrain()
held.add("person:a", {"kind": "Person", "name": "A"})
check("sweep over a kind the brain holds, even on the stand seed: stops", len(hot.needs_words(sweep, held, empty_sweeps=True)) == 1)
nokind = dict(sweep, ops=[dict(sweep["ops"][0], body=json.dumps({"kind": "Automation", "name": "x", "trigger": {"every": 9, "for_each": {}}}))])
check("a sweep naming no kind stops, stand seed or not (fail closed)", len(hot.needs_words(nokind, empty, empty_sweeps=True)) == 1)
class Live:                                             # a live brain: one find, lim 1, never every record of the kind
    def __init__(self, results): self.asked, self.client, self.results = [], self, results
    def call(self, tool, a): self.asked.append((tool, a)); return {"results": self.results}
live = Live([])
check("live brain: asked with one find, lim 1", hot.holds_any(live, {"kind": "Person"}) is False and live.asked == [("find", {"kind": "Person", "lim": 1})])
class Broken(Live):
    def call(self, tool, a): raise wire.Refused("down")
check("live brain: a find that fails counts as holding records (fail closed)", hot.holds_any(Broken([]), {"kind": "Person"}) is True)
real_one = hot.one
seen = []
hot.one = lambda client, roots, name, line, opts, *rest: (seen.append(dict(opts)), dict(line, ok=True))[1]
real_mcp = wire.Mcp
class Opened:
    def __init__(self, *a): self.origin = "http://stand.test"
    def open(self): return self
try:
    wire.Mcp, real_live = Opened, wire.LiveBrain
    wire.LiveBrain = lambda client: type("W", (), {"warm": lambda self: FakeBrain()})()
    hot.everything("http://stand.test", PACKAGES, only=("base",), stand=True)
finally:
    hot.one, wire.Mcp, wire.LiveBrain = real_one, real_mcp, real_live
check("everything() (the stand seed) runs with git False and seed True; main's opts carry neither",
      seen and all(o.get("git") is False and o.get("seed") is True for o in seen), seen)


# --words: where the operator's approval is; --accept-stops without it refuses
core, sent, line = named(WORDS, accept_stops=(F,), said_at=None)
check("named --accept-stops without --words: refused, nothing written", line["ok"] is False and sent == []
      and "--accept-stops needs --words" in line["refused"], line)
core, sent, line = named(WORDS, accept_stops=(F,), said_at="   ")
check("named --accept-stops with an empty --words: refused", line["ok"] is False and sent == [] and "needs --words" in line["refused"], line)
core, sent, held, lines, done = all_words(WORDS, accept_stops=(H,), said_at=None)
check("--all --accept-stops without --words: refused, nothing written", sent == [] and core.records == held and not done["ok"]
      and done["stops"][0].startswith("--accept-stops needs --words"), done)
try:
    hot.main(["--accept-stops", F, "--brain", "https://brain.vexa.ai", "feed"])
    check("main: --accept-stops without --words refuses", False)
except SystemExit as e:
    check("main: --accept-stops without --words refuses before any brain is reached", "needs --words" in str(e), e)

# everything() (the stand seed) refuses unless it is a stand, before any call
calls = []
real_mcp = wire.Mcp
class Counting:
    def __init__(self, *a): calls.append(a)
    def open(self): calls.append("open"); raise AssertionError("no call may be made")
wire.Mcp = Counting
try:
    for origin, flag, env, why in (("https://brain.vexa.ai", True, None, "not a stand"), ("http://127.0.0.1:18640", False, None, "stand=True"),
                                   ("https://brain.vexa.ai", True, "https://build.example:8443", "not a stand")):
        was = os.environ.pop(hot.STAND_ENV, None)
        if env:
            os.environ[hot.STAND_ENV] = env
        try:
            hot.everything(origin, PACKAGES, only=("base",), stand=flag)
            check("everything(%s, stand=%s) refuses" % (origin, flag), False)
        except SystemExit as e:
            check("everything(%s, stand=%s, $%s=%s) refuses before any call" % (origin, flag, hot.STAND_ENV, env), why in str(e) and calls == [], (e, calls))
        finally:
            os.environ.pop(hot.STAND_ENV, None)
            if was is not None:
                os.environ[hot.STAND_ENV] = was
finally:
    wire.Mcp = real_mcp
class Far:
    origin = "https://brain.vexa.ai"
    def call(self, *a): raise AssertionError("no call may be made")
for opts in ({"seed": True}, {"git": False}):
    try:
        hot.run(Far(), [PACKAGES], ["base"], dict(opts, log=False, tests=False))
        check("run(%s) on a real brain refuses" % opts, False)
    except SystemExit as e:
        check("run(%s) on brain.vexa.ai refuses before any call" % opts, "not one" in str(e), e)
check("is_stand: localhost, 127.0.0.1, ::1, *.localhost, *.test",
      all(hot.is_stand(o, {}) for o in ("http://localhost:1", "http://127.0.0.1:18640", "http://[::1]:9", "https://a.localhost", "https://stand.test")))
check("is_stand: brain.vexa.ai and any other origin no; the one named in $VEXA_STAND_ORIGIN yes",
      not hot.is_stand("https://brain.vexa.ai", {}) and not hot.is_stand("https://test.example.com", {})
      and not hot.is_stand("https://brain.vexa.ai", {hot.STAND_ENV: "https://build.example:8443"})
      and hot.is_stand("https://build.example:8443", {hot.STAND_ENV: "https://build.example:8443"}))

# ── pkg's own tree is boundary-checked too: pkg run from a dirty other tree refuses ──────────────────────────────────────────

tmp = tempfile.mkdtemp()
try:
    git = lambda cwd, *a: subprocess.run(["git", "-C", cwd, "-c", "user.email=t@t", "-c", "user.name=t"] + list(a), capture_output=True, check=True)
    origin = os.path.join(tmp, "origin.git")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
    seed = os.path.join(tmp, "seed")
    subprocess.run(["git", "clone", "-q", origin, seed], check=True, capture_output=True)
    shutil.copytree(WHERE["sample"], os.path.join(seed, "packages", "2_sample"))
    os.makedirs(os.path.join(seed, "open", "pkg"))
    with open(os.path.join(seed, "open", "pkg", "hot.py"), "w") as f:
        f.write("# pkg\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "x")
    git(seed, "push", "-q", "origin", "HEAD:main")
    trees = {}
    for name in ("packages", "pkg_clean", "pkg_dirty"):
        trees[name] = os.path.join(tmp, name)
        subprocess.run(["git", "clone", "-q", origin, trees[name]], check=True, capture_output=True)
    with open(os.path.join(trees["pkg_dirty"], "open", "pkg", "hot.py"), "a") as f:
        f.write("# the data guard, edited and not reviewed\n")
    folder = os.path.join(trees["packages"], "packages", "2_sample")
    fb = FakeBrain()
    real_here, real_packages = hot.HERE, os.environ.get("PKG_PACKAGES")
    os.environ["PKG_PACKAGES"] = os.path.join(trees["packages"], "packages")   # where the packages are (pkg.corepath)
    try:
        out = {}
        for name in ("pkg_clean", "pkg_dirty"):
            hot.HERE = os.path.join(trees[name], "open", "pkg")
            line, _, _ = hot.prepare("sample", {"holder": "t"}, {"log": False}, fb, SOURCES, {"sample": folder}, release_state)
            out[name] = line
    finally:
        hot.HERE = real_here
        if real_packages is None:
            os.environ.pop("PKG_PACKAGES", None)
        else:
            os.environ["PKG_PACKAGES"] = real_packages
    check("boundary: pkg from a clean tree at main, packages from another: passes", not out["pkg_clean"].get("refused"), out["pkg_clean"])
    check("boundary: pkg from a tree with unreviewed changes to pkg: refused, naming that tree",
          trees["pkg_dirty"] in (out["pkg_dirty"].get("refused") or "") and "package files only" in out["pkg_dirty"]["refused"], out["pkg_dirty"])
finally:
    shutil.rmtree(tmp)

# a field gone from a Type, through a real plan: the stop names it (not left to made_substrate, which only counts records)
def without_where(folder):
    files = SOURCES(folder)
    if folder != "sample":
        return files
    source = files["package.py"]
    gone = [line for line in source.split(b"\n") if line.strip().startswith(b"where = Field(")][0]
    return dict(files, **{"package.py": source.replace(gone + b"\n", b"", 1)})
without_where.names = SOURCES.names
why = hot.needs_words(plan("sample", without_where("sample"), brain, deps=without_where), brain)
check("a field removed from a Type (here a nested shape's), in a real plan: «needs the operator's words»", any("Story fields words.where" in w for w in why), why)
check("the same package unchanged: nothing", hot.needs_words(plan("sample", SOURCES("sample"), brain, deps=SOURCES), brain) == [])

# ── a dirty used package: its committed files, never another session's edits ───────────────────────────────────────────────

repo = tempfile.mkdtemp()
try:
    run = lambda *a: subprocess.run(["git", "-C", repo] + list(a), capture_output=True, check=True)
    run("init", "-q")
    shutil.copytree(WHERE["lists"], os.path.join(repo, "2_lists"))
    run("add", "-A")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x")
    folder = os.path.join(repo, "2_lists")
    check("a clean folder: its disk", hot.committed(folder) is None)
    clean = open(os.path.join(folder, "package.py"), "rb").read()
    with open(os.path.join(folder, "package.py"), "ab") as f:
        f.write(b"\n# someone else's edit\n")
    check("a dirty folder: its files as committed", hot.committed(folder)["package.py"] == clean)
    where = {"lists": folder, "sample": WHERE["sample"]}
    disk = lambda name: {"package.py": b"disk:" + name.encode()}
    disk.names = lambda: where.keys()
    seen = hot.live_sources(disk, where, {"sample"}, committed=lambda f: {"package.py": b"committed"})
    check("the package installed reads its tree; a used one its committed files",
          seen("sample")["package.py"] == b"disk:sample" and seen("lists")["package.py"] == b"committed")
finally:
    shutil.rmtree(repo)

# ── the Shell's crawl: a passing report of exactly this patch ──────────────────────────────────────────────────────────────

tmp = tempfile.mkdtemp()
try:
    sha, other = "a" * 64, "b" * 64

    def report(name, body, sha_file=None):
        folder = os.path.join(tmp, name)
        os.makedirs(os.path.join(folder, "crawl"))
        path = os.path.join(folder, "crawl", "report.json")
        with open(path, "w") as f:
            f.write(body if isinstance(body, str) else json.dumps(body))
        if sha_file:
            with open(os.path.join(folder, "patch.sha256"), "w") as f:
                f.write("%s  %s/shell.patch\n" % (sha_file, folder))
        return path
    passing = {"base": "b", "startedAt": "s", "finishedAt": "f", "pages": [{"label": "CRM", "clicks": 6, "failures": 0}],
               "clicks": 6, "failures": [], "skipped": []}
    failing = dict(passing, failures=[{"where": "CRM", "reason": "refused"}])
    check("crawl: a passing report of this patch (patch.sha256 beside it) passes", hot.crawled(report("pass", passing, sha), sha) is None)
    check("crawl: its patch_sha256 field, or its folder, also pass",
          hot.crawled(report("field", dict(passing, patch_sha256=sha)), sha) is None
          and hot.crawled(os.path.dirname(report("dir", passing, sha)), sha) is None)
    why = hot.crawled(report("fail", failing, sha), sha)
    check("crawl: a failing crawl of this very patch is refused", why and "did not pass (1 failures" in why, why)
    why = hot.crawled(report("unfinished", dict(passing, finishedAt=None), sha), sha)
    check("crawl: an unfinished crawl is refused", why and "not finished" in why, why)
    why = hot.crawled(report("nosha", passing), sha)
    check("crawl: a report that names no patch is refused", why and "names no patch" in why, why)
    why = hot.crawled(report("other", passing, other), sha)
    check("crawl: a crawl of another patch is refused", why and "is of patch bbbbbbbbbbbb" in why, why)
    why = hot.crawled(report("junk", "PASS %s" % sha, sha), sha)
    check("crawl: an unparseable report is refused, even when it names the sha", why and "cannot be read" in why, why)
    why = hot.crawled(report("shape", {"failures": "none", "clicks": 3, "pages": []}, sha), sha)
    check("crawl: a report of another shape is refused", why and "cannot be read" in why, why)
    check("crawl: no report is refused", "needs --crawled" in hot.crawled(None, sha))
finally:
    shutil.rmtree(tmp)

# ── one run (--judge): the plan judged by whoever started it, then written, or nothing ─────────────────────────────────────

def one_run(answer, words=None, brain=Recording, opts=None):
    """--all of Feed and Sample with a judge: answer(sha, lines, summary) as hot.Judge gives it. (core, what was sent, lines, summary, asked)"""
    core, asked = brain(), []
    base_shell(core)
    before, real_words = len(core.sent), with_words(words or {})

    def judge(sha, lines, summary):
        asked.append((sha, lines, summary, len(core.sent) - before))
        return answer(core, sha, summary)
    try:
        B = wire.LiveBrain(core).warm()
        todo = hot.order(["feed", "sample"], B, SOURCES, WHERE)
        lines, done = hot.combined(core, (PACKAGES, SAMPLES), todo, dict({"holder": "op", "git": False, "log": False, "tests": False, "judge": judge},
                                   **(opts or {})), B, hot.live_sources(SOURCES, WHERE, {n for n, _ in todo}), WHERE)
    finally:
        hot.needs_words = real_words
    return core, core.sent[before:], lines, done, asked


say_yes = lambda core, sha, summary: {"no": None}
accept = lambda core, sha, summary: {"no": None, "accept_stops": summary["stops_sha256"], "words": YES}
nothing = lambda core, sent, done: sent == [] and core.records.get(wire.key_id(CALLER, "installed:sample")) is None and not done["ok"] and done["batches"] == 0

core, sent, lines, done, asked = one_run(say_yes)
check("--judge, yes: asked once, before anything is sent, the plan shown ok for every package", len(asked) == 1 and asked[0][3] == 0 and asked[0][2]["ok"]
      and [l["package"] for l in asked[0][1]] == ["feed", "sample"] and all(l["ok"] and l["plan"] and l["ops"] for l in asked[0][1]), asked)
landings = sent[0]["ops"][1 + done["ops"]:]
check("--judge, yes: one batch including landings, no dry batch, and they are the judged plan to the op", len(sent) == 1 and not any(a.get("dry_run") for a in sent)
      and hot.plan_sha256(sent[0]["ops"][1:1 + done["ops"]], landings) == asked[0][0] and done["ok"] and done["judged"]["answer"] == "yes" and all(l["after"] for l in lines), done)

core, sent, lines, done, asked = one_run(lambda *a: {"no": "the judge said no: x"})
check("--judge, no: nothing sent, every line and the summary say so, exit 1", nothing(core, sent, done) and all("the judge said no: x" in l["refused"] for l in lines)
      and hot.exit_code(lines + [done]) == 1, (done, lines))

core, sent, lines, done, asked = one_run(say_yes, WORDS)
check("--judge, a stop that needs words and a yes without them: nothing sent", nothing(core, sent, done) and not asked[0][2]["ok"] and asked[0][2]["stops_sha256"]
      and "needs the operator's words" in asked[0][1][0]["refused"], done)
core, sent, lines, done, asked = one_run(lambda c, sha, m: {"no": None, "accept_stops": H[:-1] + "x", "words": YES}, WORDS)
check("--judge, a hash nobody was shown: nothing sent", nothing(core, sent, done) and done["stops"][0].startswith("the stops changed since"), done)
core, sent, lines, done, asked = one_run(lambda c, sha, m: {"no": None, "accept_stops": m["stops_sha256"]}, WORDS)
check("--judge, the right hash with no words: nothing sent", nothing(core, sent, done) and done["stops"][0] == hot.NO_WORDS, done)
core, sent, lines, done, asked = one_run(accept, WORDS)
facts = [op["body"] for op in sent[0]["ops"] if op.get("op") == "fact" and (op.get("body") or {}).get("kind") == "package_installed"] if sent else []
check("--judge, the stops accepted by their hash, with words: written, each install fact keeps them, and the plan's hash holds",
      done["ok"] and len(facts) == 2 and all(f["stops_accepted"]["words"] == YES and f["stops_accepted"]["sha256"] == asked[0][2]["stops_sha256"] for f in facts)
      and hot.plan_sha256(sent[0]["ops"][1:], [a["ops"][1] for a in sent[1:]]) == asked[0][0], done)
core, sent, lines, done, asked = one_run(accept, dict(WORDS, feed=[MISFIT] + WORDS["feed"]))
check("--judge: an accepted hash never covers --accept-misfits", nothing(core, sent, done), done)

real_sha, held = hot.plan_sha256, {}
hot.plan_sha256 = lambda rest, landing: (held.setdefault("rest", rest), real_sha(rest, landing))[1]
for label, change in (("an op added", lambda ops: ops.append({"op": "end", "id": ALL_ID, "reason": "x"})), ("an op dropped", lambda ops: ops.pop()),
                      ("a body changed", lambda ops: next(o for o in ops if o["op"] == "node").update(body="{}")), ("the order changed", lambda ops: ops.reverse())):
    held.clear()
    core, sent, lines, done, asked = one_run(lambda c, sha, m: (change(held["rest"]), {"no": None})[1])
    check("--judge, the plan changed between the judge and the write (%s): nothing sent" % label, nothing(core, sent, done) and "changed after it was judged" in done["stops"][0], done)
hot.plan_sha256 = real_sha


class Moved(Recording):
    """a core where someone makes a record at a key the plan creates, after the judge saw the plan"""


def someone(core, sha, summary):
    core.records[wire.key_id(CALLER, "installed:sample")] = {"id": wire.key_id(CALLER, "installed:sample"), "rev": 1, "body": json.dumps({"kind": "Installed", "version": "9.9.9"})}
    return {"no": None}


try:
    one_run(someone, brain=Moved)
    check("--judge, the brain changed between the judge and the write: the core refuses the batch whole", False)
except wire.Refused as e:
    check("--judge, the brain changed between the judge and the write: the core refuses the batch whole", "409" in str(e), e)


def judged(send, wait=5.0, close=True):
    """hot.Judge on a real pipe: send(write end, sha) plays flows"""
    r, out = os.pipe()
    real_out, sys.stdout = sys.stdout, __import__("io").StringIO()
    try:
        ask = hot.Judge(r, wait)
        send(out, "a" * 64)
        if close:
            os.close(out)
        got = ask("a" * 64, [], {})
        shown = json.loads(sys.stdout.getvalue())
    finally:
        sys.stdout = real_out
    child = subprocess.run(["cat"], stdin=r, capture_output=True, timeout=5).stdout      # a child of the run reads an empty input
    os.close(r), os.close(ask.fd)
    if not close:
        os.close(out)
    return got, shown, child


put = lambda text: lambda out, sha: os.write(out, text.replace("SHA", sha).encode())
got, shown, child = judged(put('{"write": "SHA"}\n'))
check("Judge: {write: this plan's hash} is a yes; the plan is shown with that hash; a child of the run cannot read the pipe",
      got["no"] is None and shown["judge"] == hot.JUDGE and shown["plan_sha256"] == "a" * 64 and child == b"", (got, shown, child))
for label, send, close, why in (("the end of input (the caller went away)", put(""), True, "went away"), ("a yes cut short, then the end", put('{"write": "SHA"}'), True, "went away"),
                                ("silence", put(""), False, "no answer to the plan in 0 s"), ("half a yes, then silence", put('{"write": "SH'), False, "no answer"),
                                ("another hash", put('{"write": "%s"}\n' % ("b" * 64)), True, "another plan"), ("a no with its reason", put('{"write": null, "why": "not named"}\n'), True, "said no: not named"),
                                ("the word yes", put("yes\n"), True, "is no answer"), ("a true", put('{"write": true}\n'), True, "is no answer"), ("a list", put("[1]\n"), True, "is no answer"),
                                ("an empty line", put("\n"), True, "is no answer")):
    got, _, _ = judged(send, 0.3 if not close else 5.0, close)
    check("Judge: %s is a no" % label, why in (got["no"] or ""), got)
for args, why in ((["--all", "--judge", "v1"], "goes with --all --dry-run"), (["--dry-run", "--judge", "v1", "feed"], "goes with --all --dry-run"), (["--all", "--dry-run", "--judge", "v2"], "not --judge v2"),
                  (["--land", "--all", "x"], "--land goes with"), (["--all", "--dry-run", "--judge", "v1", "--watch"], "neither --watch nor --gap"),
                  (["--all", "--dry-run", "--judge", "v1", "--gap", "operator:limits=x"], "neither --watch nor --gap")):
    try:
        hot.main(args + ["--brain", "https://brain.vexa.ai"])
        check("main %s refuses" % args, False)
    except SystemExit as e:
        check("main %s: refused before any brain is reached" % " ".join(args), why in str(e), e)

real_open, real_all, sent = wire.Mcp.open, hot.run_all, []
wire.Mcp.open, hot.run_all = lambda self: type("Client", (), {"call": lambda self, tool, a: sent.append(tool)})(), lambda *a: []
try: hot.main(["--all", "--dry-run", "--gap", "operator:limits=" + __file__, "--brain", "http://127.0.0.1:9", "--token-file", __file__])
except Exception as e: sent.append(repr(e))
finally: wire.Mcp.open, hot.run_all = real_open, real_all
check("--dry-run --gap: the gap record is not written", sent == [], sent)

print("%d failed" % failures)
sys.exit(1 if failures else 0)
