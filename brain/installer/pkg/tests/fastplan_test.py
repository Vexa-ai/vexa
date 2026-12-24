"""python3 installer/pkg/tests/fastplan_test.py · an install in seconds, with no fewer checks (pkg/install.py data_scope, pkg/wire.py
replay and read_back, pkg/plancache.py):

    from what changed   a plan narrowed to the records written since the last install (and every substrate one) makes the
                        same ops, the same stops and the same stops_sha256 as the full plan, over every package of the packages folder,
                        installed on an in-memory brain with a clock; a record written since that does not fit, a Type whose
                        shape changed (its misfits found), a retire, and no shapes kept (the full plan) each
    plan once per run   a dry run keeps its plan; the next run replays its reads and uses it; a rev, a grant, a new record of a
                        read kind each make it plan again
    read back           after the write, the written ops read back, and a write the brain did not keep is said
"""
import copy
import datetime
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg import hot, install as installer, plancache, wire
from pkg.disk import folders, from_disk
from pkg.install import data_scope, plan, scope_said
from pkg.load import Refused, load
from fake import FakeBrain

SOURCES, WHERE = from_disk(PACKAGES), folders(PACKAGES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else str(why)[:2000])


T0 = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)


class TimedBrain(FakeBrain):
    """the fake core with its clock: node.at on every write, at and by on every fact, and the narrow reads a live brain offers
    (find order at, find where record.facts.substrate.at exists, a record's package_installed facts). Each read counted."""
    narrow = True

    def __init__(self):
        FakeBrain.__init__(self)
        self.clock, self.at, self.reads = T0, {}, {"records": 0}

    def now(self):
        return self.clock

    def tick(self, minutes=1):
        self.clock += datetime.timedelta(minutes=minutes)
        return self.clock

    def stamp(self, record_id):
        self.at[record_id] = self.tick().isoformat()

    def add(self, key, body, changed_by=None):
        record_id = FakeBrain.add(self, key, body, changed_by)
        self.stamp(record_id)
        return record_id

    def apply(self, ops):
        before = {i: dict(r) for i, r in self.records.items()}
        facts = {i: len(f) for i, f in self.facts.items()}
        FakeBrain.apply(self, ops)
        for record_id, record in self.records.items():
            if before.get(record_id) != record:
                self.stamp(record_id)
        for record_id, held in self.facts.items():
            for fact in held[facts.get(record_id, 0):]:
                fact.setdefault("at", self.tick().isoformat())

    def get(self, record_id):
        record = FakeBrain.get(self, record_id)
        if record is not None:
            self.reads["records"] += 1
            record["at"] = self.at.get(record_id)
        return record

    def unread(self, kind):
        """every record of a kind, as the core's index sees them (not counted: the core reads them, not the plan)"""
        held = self.reads["records"]
        out = self.of_kind(kind)
        self.reads["records"] = held
        return out

    def counted(self, records):
        self.reads["records"] += len(records)
        return records

    def of_kind_since(self, kind, since):
        return self.counted([r for r in self.unread(kind) if r["at"] is None or r["at"] >= since])

    def of_kind_where(self, kind, where):
        assert where == installer.SUBSTRATE_WHERE, where
        return self.counted([r for r in self.unread(kind) if any(isinstance(f.get("body"), dict) and f["body"].get("kind") == "substrate"
                                                                 for f in r.get("facts", []))])

    def installed_facts(self, name, limit=20):
        record = self.records.get(self.sid("installed:" + name))
        facts = list(reversed(self.facts.get(record["id"], []))) if record else []
        return [f for f in facts if isinstance(f.get("body"), dict) and f["body"].get("kind") == "package_installed"][:limit]

    def of_kind_all(self, kinds):
        return self


class Whole:
    """the same brain, read as the full plan reads it: no narrow reads offered"""
    def __init__(self, brain):
        self.brain = brain

    def __getattr__(self, name):
        if name in ("of_kind_since", "of_kind_where", "installed_facts"):
            raise AttributeError(name)
        return getattr(self.brain, name)


def fact_of(brain, planned):
    """the package_installed fact an install writes in its own batch (pkg/__main__.install_fact), its shapes and reads"""
    rep, scope = planned["report"], planned["scope"]
    return {"op": "fact", "node": brain.sid("installed:" + rep["package"].lower()), "source": "test",
            "body": {"kind": "package_installed", "package": rep["package"], "version": rep["version"], "digest": rep["digest"],
                     "shapes": scope["shapes"], **({"fit_shapes": scope["fit_shapes"]} if "fit_shapes" in scope else {}), "read": scope["read"], "clean": scope["clean"], "parts": scope.get("parts")}}


def install(brain, name, sources=SOURCES):
    planned = plan(name, sources(name), brain, deps=sources)
    if planned["ops"]:
        brain.apply(planned["ops"] + [fact_of(brain, planned)])
    return planned


def stops(planned, brain):
    """the stops and their stops_sha256 as hot prints them: needs_words, bound to the plan (binding)"""
    words = hot.needs_words(planned, brain)
    return words, hot.stops_sha256([hot.binding(planned)] + words) if words else None


def both(name, brain, sources=SOURCES):
    """(narrowed, full): the same package planned on the same brain, from what changed and whole; a refusal is its text"""
    out = []
    for B in (brain, Whole(brain)):
        brain.reads["records"] = 0
        try:
            planned = plan(name, sources(name), B, deps=sources)
            out.append({"ops": planned["ops"], "stops": stops(planned, B), "scope": planned["scope"], "reads": brain.reads["records"]})
        except (Refused, wire.Refused) as e:
            out.append({"refused": str(e), "reads": brain.reads["records"]})
    return out


def same(a, b):
    return {k: a.get(k) for k in ("ops", "stops", "refused")} == {k: b.get(k) for k in ("ops", "stops", "refused")}


def bumped(name, version):
    def sources(folder):
        files = SOURCES(folder)
        return installer.with_version(files, version) if folder == name else files
    return sources


# ── every package of the folder, installed on a brain with a clock ───────────────────────────────────────────────────────

brain = TimedBrain()
todo = [n for n, _ in hot.order(sorted(WHERE), brain, SOURCES, WHERE)]
refused = {}
for name in todo:
    try:
        install(brain, name)
    except Refused as e:
        refused[name] = str(e)
check("every package of the folder installs on the in-memory brain", len(todo) >= 12 and not refused, refused)

# data written after the installs: a record of each strict kind that fits nothing (an undeclared field), and a substrate one
strict = {}
for name in todo:
    if name in refused:
        continue
    for record in brain.of_kind("Type"):
        body = json.loads(record["body"])
        if body.get("strict") and body.get("package", "").lower() == name and body["name"] not in strict \
                and all(n not in refused for n in [name]):
            strict[body["name"]] = name
check("the packages declare strict Types to check records against", len(strict) >= 3, strict)

nodiff, narrowed = [], []
for name in todo:
    a, b = both(name, brain)
    if not same(a, b):
        nodiff.append((name, a.get("refused") or a["stops"], b.get("refused") or b["stops"]))
    if "scope" in a and any(v == "since" for v in a["scope"]["read"].values()):
        narrowed.append(name)
check("no-op, every package: the plan from what changed makes the same ops, stops and stops_sha256 as the full plan", not nodiff, nodiff)
with_types = {record_body["package"].lower() for record_body in (json.loads(r["body"]) for r in brain.of_kind("Type")) if record_body.get("package")}
check("no-op: the packages with kinds are planned from what changed (not every record read)", len(narrowed) >= 8 and set(narrowed) == with_types & set(todo), (narrowed, with_types))

diffs, reads = [], {}
for name in todo:
    if name in refused:
        continue
    version = json.loads(brain.read("installed:" + name)["body"])["version"]
    parts = version.split(".")
    up = bumped(name, ".".join(parts[:-1] + [str(int(parts[-1]) + 1)]))
    a, b = both(name, brain, up)
    reads[name] = (a["reads"], b["reads"])
    if not same(a, b):
        diffs.append((name, a.get("refused") or a["stops"], b.get("refused") or b["stops"], len(a.get("ops", [])), len(b.get("ops", []))))
check("a version bump, every package: the same ops, stops and stops_sha256 as the full plan (Types' shapes unchanged: narrowed)",
      not diffs, diffs)

# ── a record written since that does not fit: found, as the full plan finds it ───────────────────────────────────────────────

from pkg.fits import fits                                     # noqa: E402
types = {json.loads(r["body"])["name"]: json.loads(r["body"]) for r in brain.of_kind("Type")}
mode = lambda k: json.loads((brain.read("kind:" + k) or {"body": "{}"})["body"]).get("mode")
kind, owner = next((k, o) for k, o in sorted(strict.items())                   # an empty record fits it
                   if not fits({"kind": k}, types[k]))
for i in range(30):                                          # under the 10% gate: one misfit is made substrate, not refused
    record_id = brain.add("test:fits:%d" % i, {"kind": kind})
    brain.at[record_id] = (T0 - datetime.timedelta(days=30)).isoformat()
misfit = brain.add("test:misfit", {"kind": kind, "not_a_field_of_it": "x"}, changed_by="someone")
a, b = both(owner, brain)
check("a record written since the install that does not fit: the narrowed plan reads its kind whole and makes it substrate, "
      "as the full plan does", same(a, b) and any(op.get("node") == misfit for op in a["ops"])
      and a["scope"]["why"].get(kind) == "a record written since does not fit", (a.get("stops"), b.get("stops"), a["scope"]["why"]))
check("and it stops for the operator's words, the same hash", a["stops"][1] and a["stops"] == b["stops"], a["stops"])
del brain.records[misfit]

# ── a Type whose shape changed: the misfit check runs over every record ──────────────────────────────────────────────────────

old = brain.add("test:old-misfit", {"kind": kind, "not_a_field_of_it": "y"})
brain.at[old] = (T0 - datetime.timedelta(days=30)).isoformat()   # written long before the install: the narrow read never sees it
a, _ = both(owner, brain)
check("(an old record the install would have made substrate is not read when the Type is unchanged: the invariant the narrow "
      "read stands on)", all(op.get("node") != old for op in a["ops"]))
# ── the recheck beside the install: the whole plan again finds what the narrow read did not, flagged in the drift ledger ────

import time                                                  # noqa: E402
RUN = tempfile.mkdtemp()
os.environ["VEXA_PKG_RUN"] = RUN
brain.narrow = False                                         # as hot.recheck reads: every record, no narrow read
found = hot.recheck_entry(brain, [owner], SOURCES)
brain.narrow = True
ledger = hot.record_recheck(found)
check("the recheck (a whole plan after the write) finds the old misfit the narrowed plan did not read",
      found[owner]["ops"] and any(op.get("node") == old for op in found[owner]["first"]) and found[owner]["stops"], found)
check("and it is in the drift ledger as recheck:<package>, flagged; drift() prints it; the package's next install reads whole",
      ledger.get("recheck:" + owner, {}).get("flag") and any(l.get("flag") and l["drift"] == "recheck:" + owner
                                                               for l in hot.drift(log=False)) and hot.flagged([owner, "x"]) == [owner],
      ledger)
started = time.time()
job = hot.spawn_recheck("http://brain.test", [PACKAGES], [owner], {}, command=[sys.executable, "-c", "import time; time.sleep(5)"])
check("the recheck runs beside: starting it takes no wait for it (%.2f s), its job file says what to plan" % (time.time() - started),
      time.time() - started < 1.5 and json.load(open(job))["todo"] == [owner])
hot.record_recheck({owner: {"ops": 0, "first": [], "stops": []}})
check("a clean recheck takes the flag out", not hot.flagged([owner]) and "recheck:" + owner not in hot.read_ledger())
installed_id = brain.sid("installed:" + owner)
fact = next(f for f in reversed(brain.facts[installed_id]) if f["body"].get("kind") == "package_installed")
kept = fact["body"]["shapes"]["types/%s.json" % kind]
kept_fit = (fact["body"].get("fit_shapes") or {}).get("types/%s.json" % kind)
check("an install records its Types' fit digests", kept_fit is not None, sorted(fact["body"]))
fact["body"]["shapes"]["types/%s.json" % kind] = "0" * 64                     # the Type changed, but not in what decides a fit
a, b = both(owner, brain)
check("a Type changed outside its name, strict and fields is not read whole for it (no record's fit can change: the planted old"
      " misfit is the earlier install's to have found)", a["scope"]["why"].get(kind) is None, a["scope"]["why"])
import json as _j
T = {"name": "T", "strict": True, "fields": {"a": {"max": 5, "note": "one"}, "b": {"shape": {"c": {"values": ["x"], "label": "C"}}}}}
U = _j.loads(_j.dumps(T)); U["fields"]["a"]["note"] = "two"; U["fields"]["b"]["shape"]["c"]["label"] = "see"; U["view"] = {"x": 1}
V = _j.loads(_j.dumps(T)); V["fields"]["b"]["shape"]["c"]["values"] = ["x", "y"]
import ast as _ast, re as _re
_src = open(os.path.join(os.path.dirname(os.path.abspath(installer.__file__)), "fits.py")).read()
_read = set()
for _n in _ast.walk(_ast.parse(_src)):          # every spec key fits reads: spec["k"], spec.get("k"), sp.get("k"), "k" in spec
    if isinstance(_n, _ast.Subscript) and isinstance(_n.value, _ast.Name) and _n.value.id in ("spec", "sp") and isinstance(_n.slice, _ast.Constant):
        _read.add(_n.slice.value)
    if isinstance(_n, _ast.Call) and isinstance(_n.func, _ast.Attribute) and _n.func.attr == "get" and isinstance(_n.func.value, _ast.Name) \
            and _n.func.value.id in ("spec", "sp") and _n.args and isinstance(_n.args[0], _ast.Constant):
        _read.add(_n.args[0].value)
    if isinstance(_n, _ast.Compare) and isinstance(_n.left, _ast.Constant) and any(isinstance(c, _ast.Name) and c.id in ("spec", "sp") for c in _n.comparators):
        _read.add(_n.left.value)
check("every key of a field's spec fits reads is in its RULES, which the fit digest covers (a new rule cannot skip the whole read)",
      _read and _read <= set(installer.FIT_RULES), (sorted(_read), installer.FIT_RULES))
check("a fit digest moves with a fit rule, nested too, and not with a note, a label or a view",
      installer.fit_shape_of(_j.dumps(T)) == installer.fit_shape_of(_j.dumps(U)) != installer.fit_shape_of(_j.dumps(V)))
fact["body"]["fit_shapes"]["types/%s.json" % kind] = "0" * 16                 # the installed release's Type was another fit
a, b = both(owner, brain)
check("a part whose Type changed still runs the misfit check: its kind read whole, the old misfit found, same ops and stops",
      same(a, b) and a["scope"]["why"].get(kind) == "its Type changed" and any(op.get("node") == old for op in a["ops"]),
      (a["scope"]["why"], a.get("stops")))
fact["body"]["shapes"]["types/%s.json" % kind] = kept
fact["body"]["fit_shapes"]["types/%s.json" % kind] = kept_fit
del fact["body"]["fit_shapes"]                                                 # an install made before fit digests: the whole
fact["body"]["shapes"]["types/%s.json" % kind] = "0" * 64                     # Type shape decides, as before
a, b = both(owner, brain)
check("a fact without fit digests: a changed Type is read whole, as before", a["scope"]["why"].get(kind) == "its Type changed",
      a["scope"]["why"])
fact["body"]["shapes"]["types/%s.json" % kind] = kept
fact["body"]["fit_shapes"] = {"types/%s.json" % kind: kept_fit}
del brain.records[old]

# ── no shapes kept (an install before this change), or not the installed release's: the full plan ───────────────────────────

kept_body = copy.deepcopy(fact["body"])
for label, change in (("no shapes kept", lambda body: body.pop("shapes")),
                      ("another release's fact", lambda body: body.update(digest="other")),
                      ("not an installer's fact", None)):
    if change:
        change(fact["body"])
    else:
        fact["by"] = "someone else"
    scope = data_scope(owner, *(lambda p: (json.loads(p["release.json"]), p))(
        installer.compile_package(lambda f: installer.files_for(f, owner, SOURCES(owner), brain, SOURCES), owner)), brain)
    a, b = both(owner, brain)
    check("fallback to the full plan when %s: every kind read whole, the same plan" % label,
          all(v is None for v in scope["since"].values()) and scope["why"] and same(a, b)
          and all(v == "all" for v in a["scope"]["read"].values()), scope["why"])
    fact["body"], fact["by"] = copy.deepcopy(kept_body), brain.caller

old_full = brain.clock
brain.clock += datetime.timedelta(hours=25)
a, b = both(owner, brain)
check("a kind not read whole for 24 h is read whole (a record that became visible keeps its old node.at)",
      all(v == "all" for v in a["scope"]["read"].values()) and same(a, b), a["scope"]["why"])

# ── substrate moves along when narrowed: an elaborated record nothing reads is marked for deletion, as in the full plan ──────

sub = brain.add("test:substrate", {"kind": kind})
brain.at[sub] = (T0 - datetime.timedelta(days=30)).isoformat()
brain.facts[sub] = [{"body": {"kind": "substrate", "stage": "elaborated", "why": ["test"]}, "source": "install", "by": brain.caller}]
brain.apply([fact_of(brain, plan(owner, SOURCES(owner), Whole(brain), deps=SOURCES))])   # a whole read, now: the kind narrows
a, b = both(owner, brain)
check("a substrate record older than the install is still moved along (read by its substrate fact), as the full plan does",
      same(a, b) and a["scope"]["read"].get(kind) == "since" and any(op.get("node") == sub for op in a["ops"]), a["scope"])
del brain.records[sub]

# ── a retire is still found (retire_automations reads the Setup's members, never the records of a kind) ─────────────────────

sbrain = TimedBrain()
S2 = from_disk(PACKAGES, SAMPLES)
for name in ("base", "shell"):
    install(sbrain, name, S2)
FEED = load("feed", S2("feed")).line["version"]


def feed(version, extra):
    def sources(folder):
        files = S2(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode()
        more = "".join('\n\nclass %s(Automation):\n    """the feed\'s own list read again: %s"""\n    scope = Inbox\n'
                       '    trigger = every(3600)\n    steps = [do.request(connection=Feed, call="items.list", as_="self", mapping=FeedItems)]\n'
                       '    interval = 3600\n' % (n, n.lower()) for n in extra)
        text = text.replace("\n\n# ── Tools", more + "\n\n# ── Tools", 1).replace('"Feed", "%s"' % FEED, '"Feed", "%s"' % version, 1)
        return dict(files, **{"package.py": text.encode()})
    return sources


install(sbrain, "feed", feed("9.0.0", ["Recount", "Resync"]))
a, b = both("feed", sbrain, feed("9.0.1", ["Recount"]))
check("a retire is still found: the dropped automation ended, with its fact, the same ops and stops as the full plan",
      same(a, b) and any(op.get("op") == "end" for op in a["ops"]) and any("retires" in w for w in a["stops"][0]), a.get("stops"))

# ── reads: what the narrowed plan reads, against the full one, with data ─────────────────────────────────────────────────────

for i in range(30, 330):
    record_id = brain.add("test:fits:%d" % i, {"kind": kind})
    brain.at[record_id] = (T0 - datetime.timedelta(days=30)).isoformat()
brain.apply([fact_of(brain, plan(owner, SOURCES(owner), Whole(brain), deps=SOURCES))])
a, b = both(owner, brain)
check("300 old records of a kind: the narrowed plan reads them not, the full plan does, the same plan (%d vs %d reads)" % (a["reads"], b["reads"]),
      same(a, b) and b["reads"] - a["reads"] >= 300, (a["reads"], b["reads"]))

# ── plan once per run: a dry run's plan kept, replayed, used; any read answered otherwise plans again ────────────────────────

from types import SimpleNamespace                         # noqa: E402
from pkg.__main__ import install as install_one              # noqa: E402
CALLER, ALL_ID = "11111111-1111-4111-8111-111111111111", "00000000-0000-0000-0000-000000000001"


class Core:
    """an MCP client over a core kept in memory (as wire_test's): whoami, get_node, walk, find and batch, all or none"""
    batch_takes, origin = {"ops", "request_id", "dry_run"}, "http://core.test"

    def __init__(self):
        self.records, self.grants, self.links, self.ended, self.batches = {}, {}, set(), set(), []

    def fork(self):
        return self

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
                raise wire.Refused(json.dumps({"status": 404, "error": "not found"}))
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
                        if op["kind"] == 110 and op["dst"] not in self.records:
                            raise wire.Refused(json.dumps({"status": 404, "error": "a landing on a Setup this batch makes"}))
                        links.add((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "unlink":
                        links.discard((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "end":
                        ended.add(op["id"])
                    elif op["op"] == "unend":
                        ended.discard(op["id"])
                    results.append({"ok": True})
            self.records, self.grants, self.links, self.ended = records, grants, links, ended
            return {"results": results}


def base_shell(core):
    return all(install_one(core, (PACKAGES, SAMPLES), n)["ok"] for n in ("base", "shell"))


core_mod = SimpleNamespace(Core=Core, CALLER=CALLER, base_shell=base_shell, SOURCES=from_disk(PACKAGES, SAMPLES),
                           WHERE=folders(PACKAGES, SAMPLES))
tmp = tempfile.mkdtemp()
plancache.DIR = os.path.join(tmp, "plans")
try:
    core = core_mod.Core()
    core_mod.base_shell(core)
    opts = {"holder": "t", "git": False, "log": False, "tests": False, "land": True, "dry_run": True}
    roots = (PACKAGES, SAMPLES)
    names = ["sample"]
    B, kept, reuse = hot.kept_plans(core, roots, names, opts)
    check("a first dry run: nothing kept, it plans", kept is None and not reuse["used"], reuse)
    src = hot.live_sources(core_mod.SOURCES, core_mod.WHERE, {"sample"})
    todo = hot.order(names, B, core_mod.SOURCES, core_mod.WHERE)
    lines, done = hot.combined(core, roots, todo, opts, B, src, core_mod.WHERE, kept=kept, reuse=reuse)
    first_ops = [l.get("ops") for l in lines]
    B2, kept, reuse = hot.kept_plans(core, roots, names, dict(opts, dry_run=False))
    check("the real run after it: the kept plan used, its reads replayed and answered the same", kept is not None and reuse["used"], reuse)
    lines2, done2 = hot.combined(core, roots, hot.order(names, B2, core_mod.SOURCES, core_mod.WHERE), dict(opts, dry_run=False), B2, src,
                                 core_mod.WHERE, kept=kept, reuse=reuse)
    check("it writes the kept plan, the line says so, and every op reads back as written",
          done2["ok"] and all(l.get("planned") == "kept" for l in lines2) and all(not l["after"]["differ"] for l in lines2)
          and [l.get("ops") for l in lines2] == first_ops, (done2, [l.get("after") for l in lines2]))
    check("after the write the kept plan is dropped", plancache.load(reuse["key"])[0] is None)

    def moved(label, change):
        core = core_mod.Core()
        core_mod.base_shell(core)
        B, kept, reuse = hot.kept_plans(core, roots, names, opts)
        hot.combined(core, roots, hot.order(names, B, core_mod.SOURCES, core_mod.WHERE), opts, B, src, core_mod.WHERE, kept=kept, reuse=reuse)
        change(core)
        B, kept, reuse = hot.kept_plans(core, roots, names, dict(opts, dry_run=False))
        check("plan again when %s between the dry run and the real run" % label,
              kept is None and not reuse["used"] and "moved" in (reuse["why"] or ""), reuse)

    def rev(core):
        record_id = next(i for i, r in core.records.items() if json.loads(r["body"]).get("kind") == "Installed")
        core.records[record_id] = dict(core.records[record_id], rev=core.records[record_id]["rev"] + 1)

    def grant(core):
        record_id = next(i for i, r in core.records.items() if json.loads(r["body"]).get("kind") == "Setup")
        core.grants.setdefault(record_id, []).append({"holder": "22222222-2222-4222-8222-222222222222", "kind": "change"})

    def new_record(core):
        record_id = wire.key_id(core_mod.CALLER, "installed:other")   # Installed is read whole; Setups only the installed ones'
        core.records[record_id] = {"id": record_id, "rev": 1, "body": json.dumps({"kind": "Installed", "package": "Other", "version": "1.0.0"})}

    hot.record_recheck({"sample": {"ops": 2, "first": [], "stops": []}})
    core = core_mod.Core()
    core_mod.base_shell(core)
    B, kept, reuse = hot.kept_plans(core, roots, names, opts)
    check("a package the recheck flagged: no kept plan, every record read (no narrow read)",
          kept is None and B.narrow is False and "recheck flagged" in reuse["why"], reuse)
    hot.record_recheck({"sample": {"ops": 0}})

    moved("a rev moved", rev)
    moved("a grant was added (no rev moves)", grant)
    moved("a record of a kind it read was made", new_record)

    # read back: a write the brain did not keep is said
    written = [{"op": "node", "key": "test:kept", "body": json.dumps({"kind": "Note", "a": 1})}]
    core = core_mod.Core()
    core.call("batch", {"ops": written})
    bodies = wire.expected_bodies(written, lambda i: None, core_mod.CALLER)
    check("read back: a node written reads back as written", not wire.read_back(core, written, bodies, core_mod.CALLER)["differ"])
    core.records[wire.key_id(core_mod.CALLER, "test:kept")]["body"] = json.dumps({"kind": "Note", "a": 2})
    check("read back: a body that is not the one written is said",
          wire.read_back(core, written, bodies, core_mod.CALLER)["differ"])
finally:
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(RUN, ignore_errors=True)

# ── narrow_many: every kind's narrow reads at once, then each kind answered from them, the same records ───────────────────

class Counted(Core):
    def __init__(self):
        super().__init__()
        self.finds = 0

    def call(self, tool, a):
        self.finds += tool == "find"
        return super().call(tool, a)


counted = Counted()
for i, kind in enumerate(["NarrowA", "NarrowA", "NarrowB", "NarrowC"]):
    rid = wire.key_id(CALLER, "test:narrow:%d" % i)
    counted.records[rid] = {"id": rid, "rev": 1, "body": json.dumps({"kind": kind, "n": i})}
since, where = {"NarrowA": "2000-01-01T00:00:00+00:00", "NarrowB": "2000-01-01T00:00:00+00:00"}, {"NarrowA": installer.SUBSTRATE_WHERE}
one = wire.LiveBrain(counted, CALLER)
alone = sorted(r["id"] for k in since for r in one.of_kind_since(k, since[k])) + sorted(r["id"] for r in one.of_kind_where("NarrowA", where["NarrowA"]))
many = wire.LiveBrain(counted, CALLER).narrow_many(since, where)
finds = counted.finds
together = sorted(r["id"] for k in since for r in many.of_kind_since(k, since[k])) + sorted(r["id"] for r in many.of_kind_where("NarrowA", where["NarrowA"]))
check("narrow_many: each kind's narrow read answers the same records as read alone, and asks find nothing again",
      together == alone and len(alone) == 5 and counted.finds == finds, (together, alone, counted.finds, finds))

print("fastplan: %d failed" % failures)
sys.exit(1 if failures else 0)
