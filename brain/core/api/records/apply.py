"""Apply: one manager says what records should exist; the difference is written in one transaction.

A manager is the name its Setup is landed under on "all". It owns the nodes filed (`in`) in its landed Setup, and the nodes at the keys
that landed Setup's `owns` lists, under its lander, as the operator landed it (core_apply_owns). `owns` is keys only and confers no
sight, change, grant or filing: it sorts the desired keys, and each op is checked as the caller's own.

The caller sends the whole set it means that manager to own: the Setup first, then every record, each at a key, with the links and
grants it names. A record's id is the one a batch derives: the key's alias first, else the caller's key id or the group's space key id.
Inside one transaction, under an advisory lock on the manager, the database reads the diff (core_apply_diff): which records to create,
edit, bring back or retire, which links and grants are missing, and facts about what that alters. Facts are not decisions here: the
caller judges them.

A record another manager owns, one in no manager's Setup (a person's own, or hidden from the caller) and one two managers own are
conflicts: the whole apply is refused, listed by key and holder. A Collection in no manager's Setup whose key is in the folder of another
manager's Setup in force names that Setup (folder_held_by). A record in no manager's Setup is taken into the manager instead, in
the same apply, only when core_apply_adoptable says so. Its kind is the desired kind, the operator wrote it and every revision of it, and
one of these ties it to the manager:
  by package     its body names the manager as its package;
  by setup       it has no package field, and the operator filed it only in an older Setup named the manager;
  by automation  it is an automation's own Identity at that automation's key, which the manager's Automation runs as;
  by key         it is a Collection whose key names the folder of the manager's Setup in force, and that Setup has no list of its records.
facts.adopted lists each one with that evidence (by, and the Setup's or the Automation's id) and with what others linked, wrote and
filed under it, hashed with the rest, so a dry run shows it. An adopted record is always an edit at the rev the diff read, even of the
same body, so a change to it after that read is refused as it is written.

Three ways to call it, on one path: the diff is read, and its ops run through write() (op_begin first, so only an operator may; every
check, trigger and receipt of a batch applies).
  dry_run         rolls back and answers the diff with its hash (HASH).
  expect          commits only when the diff read in this transaction has the hash a dry run answered. The hash covers base, the
                  manager's landed Setup and its rev, so another base is another hash.
  commit_if_only  a list of key names, for a caller that judges by names and not by the diff. It commits in that one transaction only
                  when every key the answer carries is one of the names; any other key rolls it back and answers as a dry run (its hash
                  good for an expect), with the keys that stopped it.
None of the three: refused, and nothing is read or written.

A key is a fact of the diff ("misfits"), one of its access facts ("access.grants"), an op kind ("op:retire"), or one of the two checks
only commit_if_only reads: "kind_changed" (an edit whose stored record has another kind) and "rev_differs" (an edit whose rev is not the
one the caller passed in revs, {key: rev}). It is carried when its value is anything but empty. The keys are a closed list,
shared/contracts/api.v1/apply.keys.json: a name outside it is refused, a key the answer carries outside it does not commit, and an
answer without the access facts does not commit. The checks are answered beside the diff, not in it: the hash is the dry run's.

The landing (110 from "all") is the last op of the same transaction. request_id answers a resend from its receipt, as write() does.
Only an operator may call it (core_apply_diff: 42501). Nothing here names what a manager is: Setup, Kind and the core's own records are
the core's.
"""

import hashlib
import json
import os
import re

from core.api.records import batch
from core.api.records import kinds
from core.api.records import nodes
from core.api.records import operations
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

ALL = transaction.ALL
LANDING = 110
FIELDS = {"key", "space", "body", "links", "grants"}
DESIRED_MAX = 5000  # the most records in one set
LINKS_MAX = 200               # links, and grants, one record names
SHA = re.compile(r"[0-9a-f]{64}")
OWNS_MAX, OWN_KEY_MAX = 20000, 512  # the Setup's `owns`: keys only, as core_apply_owns reads them
AN_ID = re.compile(r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}")
LOCK_SPACE = 20261217  # apply's advisory locks, a key space of two ints: apart from 7001, 7005 and 7110 (one bigint each, core_write_locks)
HASH = "plan_sha256"          # the answer's name for the diff's hash, the one expect sends back
_KEYS = json.load(open(os.path.dirname(os.path.abspath(__file__)) + "/../../../shared/contracts/api.v1/apply.keys.json"))
CHECKS = tuple(_KEYS["checks"])            # read only for commit_if_only, answered beside the diff (not hashed)
VOCAB = frozenset(_KEYS["facts"] + ["access." + k for k in _KEYS["access"]] + ["op:" + k for k in _KEYS["ops"]] + _KEYS["checks"])
ONLY_MAX, REVS_MAX = 100, DESIRED_MAX + 1


class Stopped(Exception):
    """commit_if_only found a key not allowed: raised inside the transaction after the ops ran, so it rolls back whole, as a dry run does"""
    def __init__(s, out): s.out = out


def canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
def digest(x): return hashlib.sha256(canon(x).encode()).hexdigest()
def uuid_or(x, what): return transaction.U(x, what) if x is not None else None


def link_kind(k, grant):
    """a link's kind as a number: core words and numbers by kind_of, a declared link name by kind_named (read before the transaction)"""
    n = kinds.kind_named(k) if isinstance(k, str) and k not in kinds.KINDS and not k.isdecimal() else kinds.kind_of(k)
    if grant and n not in (2, 3): raise errors.Fail(400, "a grant is see or change")
    if not grant and n in (2, 3): raise errors.Fail(400, "see and change go in grants, by their holder")
    if n == LANDING: raise errors.Fail(400, "the landing is apply's own")
    return n


def end_of(x, grant, n):
    """one link {kind, dst | dst_key (+ dst_space)} or grant {kind, holder | holder_key (+ holder_space)}, for core_apply_diff"""
    w = "holder" if grant else "dst"
    if not isinstance(x, dict) or set(x) - {"kind", w, w + "_key", w + "_space"}:
        raise errors.Fail(400, "desired[%d]: a %s is {kind, %s | %s_key, %s_space?}" % (n, "grant" if grant else "link", w, w, w))
    if (x.get(w) is None) == (x.get(w + "_key") is None): raise errors.Fail(400, "desired[%d]: name %s or %s_key, one of them" % (n, w, w))
    if x.get(w + "_key") is not None and not (isinstance(x[w + "_key"], str) and 1 <= len(x[w + "_key"]) <= 200):
        raise errors.Fail(400, "desired[%d]: a key is 1 to 200 characters" % n)
    if x.get(w) is not None and x.get(w + "_space") is not None: raise errors.Fail(400, "desired[%d]: %s_space goes with %s_key" % (n, w, w))
    return {"kind": link_kind(x.get("kind"), grant), w: uuid_or(x.get(w), w), w + "_key": x.get(w + "_key"),
            w + "_space": uuid_or(x.get(w + "_space"), w + "_space")}


def items_of(a):
    """(manager, [setup, desired...] checked and in core_apply_diff's form, each record's body text as written: body_text)"""
    mgr, setup, desired = a.get("manager"), a.get("setup"), a.get("desired")
    if not isinstance(mgr, str) or not 1 <= len(mgr) <= 200: raise errors.Fail(400, "manager: the name its Setup is landed under, 1 to 200 characters")
    if not isinstance(setup, dict) or "space" in setup: raise errors.Fail(400, "setup is {key, body, links?, grants?}, at the caller's own key")
    if not isinstance(desired, list) or len(desired) > DESIRED_MAX: raise errors.Fail(400, "desired is a list of at most %d records" % DESIRED_MAX)
    items, texts = [], []
    for n, d in enumerate([setup] + desired):
        if not isinstance(d, dict) or set(d) - FIELDS: raise errors.Fail(400, "desired[%d] is {key, space?, body, links?, grants?}" % (n - 1))
        if not isinstance(d.get("key"), str) or not 1 <= len(d["key"]) <= 200: raise errors.Fail(400, "desired[%d]: a key is 1 to 200 characters" % (n - 1))
        links, grants = d.get("links") or [], d.get("grants") or []
        if not isinstance(links, list) or not isinstance(grants, list) or len(links) > LINKS_MAX or len(grants) > LINKS_MAX:
            raise errors.Fail(400, "desired[%d]: links and grants are lists of at most %d" % (n - 1, LINKS_MAX))
        text = nodes.body_text(d.get("body"))            # 400 unless a JSON object, or the exact text of one
        items.append({"key": d["key"], "space": uuid_or(d.get("space"), "space"), "body": json.loads(text),
                      "links": [end_of(x, False, n - 1) for x in links], "grants": [end_of(x, True, n - 1) for x in grants]})
        texts.append(text)
    if items[0]["body"].get("kind") != "Setup" or items[0]["body"].get("name") != mgr:
        raise errors.Fail(400, "setup's body is a Setup whose name is the manager")
    owns = items[0]["body"].get("owns", [])
    if not (isinstance(owns, list) and len(owns) <= OWNS_MAX and all(isinstance(k, str) and 1 <= len(k) <= OWN_KEY_MAX and not AN_ID.fullmatch(k) for k in owns)):
        raise errors.Fail(400, "setup's owns is a list of at most %d keys of 1 to %d characters, none of them an id" % (OWNS_MAX, OWN_KEY_MAX))
    return mgr, items, texts


def ops_of(d, items, texts):
    """(the diff's ops as hashed and answered; the write ops, op_begin first and the landing last; ops per kind)"""
    shown, made, back, edits, links, gone = [], [], [], [], [], []
    per = {}

    def tally(kind, what):
        k = per.setdefault(kind or "-", {}); k[what] = k.get(what, 0) + 1
    for rec in d["items"]:
        it, text = items[rec["i"]], texts[rec["i"]]
        at = {"key": it["key"], "space": it["space"]} if it["space"] else {"key": it["key"]}
        tally(rec.get("kind"), rec["state"])
        if rec["state"] == "create":
            shown.append(dict(at, op="create", id=rec["id"], kind=rec.get("kind"), body_sha256=digest(it["body"])))
            made.append(dict(at, op="node", body=text))
        if rec.get("unend"):
            tally(rec.get("kind"), "unend")
            shown.append(dict(at, op="unend", id=rec["id"]))
            back.append({"op": "unend", "id": rec["id"], "reason": "apply"})
        if rec["state"] == "edit":
            shown.append(dict(at, op="edit", id=rec["id"], rev=rec["rev"], kind=rec.get("kind"), body_sha256=digest(it["body"])))
            edits.append({"op": "edit", "id": rec["id"], "rev": rec["rev"], "body": text})
        for x in rec["links"]:
            shown.append(dict(at, op="link", kind=x["kind"], dst=x["dst"]))
            links.append({"op": "link", "src": rec["id"], "dst": x["dst"], "kind": x["kind"]})
        for x in rec["grants"]:
            shown.append(dict(at, op="grant", kind=x["kind"], holder=x["holder"]))
            links.append({"op": "link", "src": x["holder"], "dst": rec["id"], "kind": x["kind"]})
    for r in d["retire"]:
        tally(r.get("kind"), "retire")
        shown.append(dict({k: r[k] for k in ("id", "key", "space", "kind") if r.get(k) is not None}, op="retire"))
        gone.append({"op": "end", "id": r["id"], "reason": "retired"})
    land = [{"op": "link", "src": ALL, "dst": d["setup"], "kind": LANDING}] if d["landing"] else []
    if land: shown.append({"op": "land", "setup": d["setup"]})
    first = [{"op": next(k for k, f in operations.OPS.items() if f is operations.op_begin)}]   # op_begin: a batch's first op, by a member of the operator's group
    return shown, first + made + back + edits + links + gone + land, per


def only_of(a):
    """(the allowed names, revs) of a commit_if_only call, checked before the transaction: each name one of VOCAB"""
    cu, revs = a.get("commit_if_only"), a.get("revs")
    if not isinstance(cu, list) or not cu or len(cu) > ONLY_MAX or not all(isinstance(x, str) and 1 <= len(x) <= 100 for x in cu):
        raise errors.Fail(400, "commit_if_only is a list of 1 to %d key names" % ONLY_MAX)
    bad = [x for x in cu if x not in VOCAB]
    if bad: raise errors.Fail(400, "commit_if_only: no key named %s (shared/contracts/api.v1/apply.keys.json)" % bad[:5], reason="apply_key_unknown")
    if revs is None: revs = {}
    if not isinstance(revs, dict) or len(revs) > REVS_MAX or not all(
            isinstance(k, str) and 1 <= len(k) <= 200 and isinstance(v, int) and not isinstance(v, bool) for k, v in revs.items()):
        raise errors.Fail(400, "revs is {key: rev} of at most %d records" % REVS_MAX)
    return list(dict.fromkeys(cu)), revs


def checks(c, shown, revs):
    """kind_changed and rev_differs of the diff's edits, read in the apply's own transaction"""
    edits = [op for op in shown if op["op"] == "edit"]
    stored = dict(c.execute("SELECT id::text, CASE WHEN left(ltrim(body), 1) = '{' AND pg_input_is_valid(body, 'jsonb') THEN body::jsonb ->> 'kind' END"
                            " FROM node WHERE id = ANY(%s::uuid[])", ([op["id"] for op in edits],)).fetchall()) if edits else {}
    kind_changed = [{"key": op.get("key"), "from": stored[str(op["id"])], "to": op.get("kind")} for op in edits
                    if stored.get(str(op["id"])) not in (None, op.get("kind"))]
    rev_differs = [{"key": op.get("key"), "rev": op.get("rev"), "passed": revs[op["key"]]} for op in edits
                 if op.get("key") in revs and op.get("rev") != revs[op["key"]]]
    return {"kind_changed": kind_changed, "rev_differs": rev_differs}


EMPTY: tuple = (None, False, 0, "", [], {})


def carried(out, got):
    """every key the answer carries (value not empty): its facts by name (ops counted as op:<kind>), its access facts as
    access.<name>, each op kind as op:<kind>, the checks by name. Whatever the answer carries is named, known or not"""
    facts, access = out["facts"], out["facts"].get("access")
    keys = {k for k, v in facts.items() if k not in ("ops", "access") and v not in EMPTY}
    if not isinstance(access, dict): keys.add("access")         # no access facts: a key outside VOCAB, so it does not commit
    else: keys |= {"access." + k for k, v in access.items() if v not in EMPTY}
    keys |= {"op:" + str(op.get("op")) for op in out["ops"]} | {k for k in CHECKS if got.get(k) not in EMPTY}
    return keys


def stopping(names, out, got):
    """the keys the answer carries that are not among the names (sorted): empty, and it commits"""
    return sorted(carried(out, got) - set(names))


def run(me, a):
    """the apply call (GENERIC "apply"): dry_run (from the tool call) answers the diff and keeps nothing; expect writes it"""
    expect, dry = a.get("expect"), bool(getattr(context.AGENT, "dry", False))
    if expect is not None and not (isinstance(expect, str) and SHA.fullmatch(expect)): raise errors.Fail(400, "expect is the %s a dry run answered (64 hex)" % HASH)
    if dry and expect is not None: raise errors.Fail(400, "dry_run reads the diff; expect writes it: send one")
    once = a.get("commit_if_only") is not None
    if once and (dry or expect is not None): raise errors.Fail(400, "commit_if_only writes in one call: send it without dry_run or expect")
    if not once and not dry and expect is None:
        raise errors.Fail(400, "apply writes only a diff already read: send dry_run, then expect with its %s (or commit_if_only)" % HASH)
    names, revs = only_of(a) if once else (None, None)
    mgr, items, texts = items_of(a)                  # link names resolved here, before the transaction (kind_named reads on its own)
    box = {}

    def diff(c):
        # Lock order (the manager's lock first, then the brain-wide ones). Whether this run needs 7005 (an `in` link
        # it adds, a create in a group's key space) is known only from the diff: the input names links that may be there already, so a
        # pre-check from it would take 7005 on runs that add nothing. So the manager's lock comes first, then the diff, then write()'s
        # write_locks locks 7005 (and 7001, 7110) if the ops need it, before any node or bucket lock. No cycle: the manager's lock is
        # the first lock of its transaction (write() calls make() right after the receipt read, which locks nothing), and only apply
        # locks in LOCK_SPACE, always as its first. A transaction that waits for the manager's lock therefore owns no lock that
        # another one waits for, so no wait goes round in a circle; at worst two names share a hash and their applies run one by one.
        # Invariant: no lock in LOCK_SPACE is acquired after any other lock: not by a trigger, a
        # nested apply, or a batch op that calls into apply. One that ever must, acquires it in a transaction of its own.
        c.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOCK_SPACE, "apply:" + mgr))   # one apply of a manager at a time
        d = c.execute("SELECT core_apply_diff(%s, %s::jsonb)", (mgr, json.dumps(items))).fetchone()[0]
        if d["conflicts"]:
            raise errors.Fail(409, "apply refused: records the manager does not own sit at desired keys", reason="apply_conflict",
                         conflicts=d["conflicts"], base=d["base"])
        shown, ops, per = ops_of(d, items, texts)
        out = {"base": d["base"], "ops": shown, "facts": dict(d["facts"], ops=per)}
        sha = digest(out)
        if expect is not None and sha != expect:
            raise errors.Fail(409, "the diff is not the one read: read it again (dry_run) and judge it", reason="apply_stale",
                         base=d["base"], **{HASH: sha})
        box["out"] = dict(out, **{HASH: sha})
        if once:
            got = checks(c, shown, revs)
            box["out"].update(got, stopped=stopping(names, out, got))
        return ops

    def post(c, done):
        if once and box["out"]["stopped"]: raise Stopped(done + [box["out"]])   # after the ops ran, as a dry run's answer: rolled back
        return box["out"]

    try:
        got = batch.write(me, [], post=post, make=diff)
    except Stopped as s:                             # nothing kept: the dry run's answer, said stopped
        return dict(s.out[-1], written=0, committed=False, dry_run=True)
    last = got[-1] if got and isinstance(got[-1], dict) and HASH in got[-1] else None
    if last is None:                                 # write() answered a keyed create that found a node (Existing): nothing was written
        raise errors.Fail(409, "a record appeared at a desired key while the apply ran: read it again", reason="apply_stale")
    return dict(last, written=len(got) - 1, **({"committed": True} if once else {}))
