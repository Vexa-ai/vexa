"""Piece 25: an account and its company, by the domain of its email. A Company given a domain makes a CompanyDomain keyed by that
domain (first wins); an account links About the Company its domain names, through that one hop; free mail never links."""

import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.corepath import packages_root, seed_root  # noqa: E402
import automations as core
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "people")
body = lambda path: json.loads(parts[path])
failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


# the account→company link: a Company's domain names it through a CompanyDomain keyed by the domain; an account links About it
auto = lambda n: body("automations/%s.json" % n)
KEY = {"key": {"copy": "record.domain"}, "space": "@seed:people:accounts-group", "prefix": "company_domain"}
CO = "@seed:collection:companies"; VA = "@seed:people:vexa-accounts"
for n, scope, trig in (("company-domain-new", CO, "change"), ("company-domain-imported", VA, "change"), ("company-domain-new-made", CO, "create"), ("company-domain-imported-made", VA, "create")):
    a = auto(n); st = a["steps"]
    check(n + ": only a Company with a domain, not an empty one", core.holds(a["when"], {"record": {"domain": "a.com"}}) and not core.holds(a["when"], {"record": {"domain": ""}}) and not core.holds(a["when"], {"record": {}}))
    check(n + ": a Company given a domain makes the CompanyDomain at that key, holding the Company's own id", a["scope"] == scope and
          a["trigger"] == ({"on": "change", "kind": "Company", "field": "domain"} if trig == "change" else {"on": "create", "kind": "Company"}) and len(st) == 1 and st[0]["action"] == "create" and st[0]["key"] == KEY
          and st[0]["body"] == {"kind": "CompanyDomain", "domain": {"copy": "record.domain"}, "company": {"copy": "node"}}, json.dumps(a)[:400])
for n, trig in (("account-company-new", {"on": "create", "kind": "VexaAccount"}), ("account-company-changed", {"on": "change", "kind": "VexaAccount", "field": "domain"})):
    a = auto(n); st = a["steps"]
    check(n + ": the account links About (103) the Company its domain names, one hop through the CompanyDomain; nothing is unlinked",
          a["trigger"] == trig and st == [{"action": "link", "kind": 103, "src": "record", "dst": dict(KEY, via="company")}], json.dumps(st))
    w = a["when"]
    check(n + ": a company domain passes; free mail, no domain or an empty one never link", core.holds(w, {"record": {"domain": "locobuzz.com"}})
          and not any(core.holds(w, {"record": {"domain": d}}) for d in ("gmail.com", "outlook.com", "proton.me", "yandex.com", "me.com"))
          and not core.holds(w, {"record": {}}) and not core.holds(w, {"record": {"domain": ""}}))
check("VexaAccount and Company both declare domain", "domain" in body("kinds/VexaAccount.json")["fields"] and "domain" in body("kinds/Company.json")["fields"])
check("CompanyDomain is the accounts group's, like the accounts", body("types/CompanyDomain.json")["access"] == body("types/AccountRow.json")["access"])

# ---- run for real in the core's worker, against a stand-in store: first wins, the hop, a domain with no company ------------------
import copy as _copy, types
sys.path.insert(0, os.path.join(BRAIN, "core", "api"))
import seedkeys
OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; ME = "11111111-1111-4111-8111-111111111111"
C1, C2, ACC = "c1c1c1c1-0000-4000-8000-000000000001", "c2c2c2c2-0000-4000-8000-000000000002", "acacacac-0000-4000-8000-000000000003"


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


NODES, WRITES = {}, []
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    return dict(_copy.deepcopy(NODES[nid]), id=nid, rev=1, facts=[])
def write(caller, ops, pre=None, post=None):
    WRITES.append(ops)
    for o in ops:
        if o.get("op") == "node":
            nid = seedkeys.space_key_id(o["space"], o["key"]) if "space" in o else o["key"]
            if nid not in NODES: NODES[nid] = {"body": json.dumps(o["body"]), "by": caller, "links": []}   # the same key again: existing, nothing written
    return [{"id": "x"} for _ in ops]
S = types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP, ALL="x", erased=lambda p: False,
                          AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=lambda c, q: {"results": []}), kind_of=lambda k: k)
import worker as W, limits as LM
W.LIMS, W.CEILS, _ = LM.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))
W.S = S
wk = W.Worker(OP); wk.vals = {}


def run(name, node, rec, item):
    a = auto(name); ab = dict(a, run_as=ME)
    if not core.holds(a["when"], {"record": rec}): return "skipped"
    try:
        for i, st in enumerate(a["steps"]):
            wk.step(i, st, {"run_as": ME, "node": node, "record": rec}, ab, name, item, {"automation": name, "rev": 1, "item": item, "depth": 1})
        return "done"
    except W.Refused as e: return "refused: %s" % e


GROUP = seedkeys.key_id(OP, "people:accounts-group")
IDX = seedkeys.space_key_id(GROUP, "company_domain:locobuzz.com")
check("a Company made with its domain makes the CompanyDomain, holding its id, written by People's identity",
      run("company-domain-new-made", C1, {"kind": "Company", "domain": "locobuzz.com"}, "i1") == "done" and IDX in NODES
      and json.loads(NODES[IDX]["body"]) == {"kind": "CompanyDomain", "domain": "locobuzz.com", "company": C1} and NODES[IDX]["by"] == ME, NODES.get(IDX))
run("company-domain-imported", C2, {"kind": "Company", "domain": "locobuzz.com"}, "i2")
check("a second Company with the same domain changes nothing: the first wins", json.loads(NODES[IDX]["body"])["company"] == C1)
WRITES.clear()
r = run("account-company-new", ACC, {"kind": "VexaAccount", "domain": "locobuzz.com"}, "i3")
check("a new account links About (103) the first Company, through the one hop", r == "done" and WRITES == [[{"op": "link", "src": ACC, "dst": C1, "kind": 103}]], (r, WRITES))
WRITES.clear()
r = run("account-company-changed", ACC, {"kind": "VexaAccount", "domain": "nobody.example"}, "i4")
check("an account whose domain names no company ends refused, writing nothing", r.startswith("refused: no company_domain:nobody.example") and WRITES == [], (r, WRITES))
check("a free-mail account is never run", run("account-company-new", ACC, {"kind": "VexaAccount", "domain": "gmail.com"}, "i5") == "skipped")
NODES[IDX]["by"] = "99999999-9999-4999-8999-999999999999"
r = run("account-company-new", ACC, {"kind": "VexaAccount", "domain": "locobuzz.com"}, "i6")
check("a CompanyDomain someone else wrote last is never followed", r.startswith("refused:") and "someone else" in r, r)
NODES[IDX]["by"] = ME

# ---- the hourly pass: the accounts made before install, 200 an hour, in the accounts group's key space (it is paged) -----------
eh, an = auto("account-company-every-hour"), auto("account-company-new")
check("every hour, over VexaAccounts in the accounts group's key space, with the same conditions and the same link as a new account",
      eh["trigger"] == {"every": 3600, "for_each": {"kind": "VexaAccount", "space": "@seed:people:accounts-group", "when": an["when"]}}
      and eh["steps"] == an["steps"] and eh["scope"] == "@seed:people:vexa-accounts", eh["trigger"])
A2, A3, A4 = "a2a2a2a2-0000-4000-8000-000000000004", "a3a3a3a3-0000-4000-8000-000000000005", "a4a4a4a4-0000-4000-8000-000000000006"
NODES[A2] = {"body": json.dumps({"kind": "VexaAccount", "domain": "locobuzz.com"}), "by": OP, "links": []}
NODES[A3] = {"body": json.dumps({"kind": "VexaAccount", "domain": "gmail.com"}), "by": OP, "links": []}
NODES[A4] = {"body": json.dumps({"kind": "Company", "domain": "locobuzz.com"}), "by": OP, "links": []}
def walk(caller, q):
    if q.get("node") == [caller]: raise Fail(404)   # as live: an Identity's own node is the operator's alone (core: own_groups, 14 Dec 2026)
    if q.get("kind") == ["change"] and q.get("node") == [GROUP]: return {"results": [{"id": i, "depth": 1} for i in (A2, A3, A4, IDX)]}
    return {"results": []}
S.reads.walk = walk
class Groups:                                       # core_groups() read as run_as: itself, its groups, "all"
    def __init__(s, me): s.me = me
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=None):
        return types.SimpleNamespace(fetchall=lambda: [(s.me,), (GROUP,), (S.ALL,)] if s.me == ME else [(s.me,), (S.ALL,)])
S.tx = Groups
ab = dict(eh, run_as=ME, id="every-hour"); fe = dict(eh["trigger"]["for_each"], space=GROUP)
got = wk.for_each_nodes({"id": "every-hour", "body": json.dumps(ab), "by": OP}, fe)
check("the pass picks the accounts with a company domain in the group's space: not free mail, not a Company, not the index", got == [A2], got)

ci = auto("company-domain-every-hour")
check("every hour, over the Companies with a domain in the operator's Companies, the same CompanyDomain write (first wins)",
      ci["scope"] == CO and ci["trigger"] == {"every": 3600, "for_each": {"kind": "Company", "when": {"all": [{"path": "record.domain", "op": "ne", "value": ""}]}}}
      and ci["steps"] == auto("company-domain-new-made")["steps"], ci)
sys.exit(failed > 0)
