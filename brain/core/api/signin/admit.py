"""Who may sign in: the invited, and anyone when open sign-in is on."""

import json
import re
import time
import uuid

from core.api.records import erase
from core.api.records import keys as records_keys
from core.api.records import writers
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import session

def admitted(cfg, addr, hd):
    """an exact allowed address, in a domain of <HD>, whose id token's `hd` names that same domain (the provider is
    authoritative for a Workspace address only when `hd` names its domain; no `hd`, a personal account, is never admitted)"""
    if not isinstance(addr, str) or not isinstance(hd, str) or addr.count("@") != 1: return False
    a = addr.lower(); dom = a.split("@")[1]
    return a in cfg["allow"] and hd == dom and dom in cfg["hd"]


ADDRESS = re.compile(r"[^@\s\x00-\x1f\x7f]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+\Z")


def open_person(cfg, addr, hd=None):
    """open sign-in: on, and an address of a plain shape outside our own domains (<HD>: those sign in only through the
    allow-list, where the provider's `hd` proves the Workspace account; a consumer account bearing one of our addresses is never admitted;
    a subdomain of one of them counts as ours). An added provider with domains: an address in exactly one of them instead, named by its
    domain claim (hd) too where it declares one"""
    if not cfg.get("open") or not isinstance(addr, str) or len(addr) > 254: return False
    a = addr.lower(); d = a.split("@")[-1]
    if cfg.get("domains"): return bool(ADDRESS.match(a)) and d in cfg["domains"] and (not config.doors(cfg).domain_claim or hd == d)
    return bool(ADDRESS.match(a)) and not any(d == x or d.endswith("." + x) for x in cfg["hd"])   # an address in a subdomain of ours is ours too


INVITES_KEY = "signin:invited"   # the invite list: one node at this key in the operator's namespace (only the operator can make it)


def invited(cfg, addr, sub):
    """open sign-in "invited" (only the persons the operator invites): the address or the provider's subject is on the operator's
    invite list, read fresh on every call (no cache: taking someone off ends their session on their next request).
    The list is the node keyed signin:invited in the operator's namespace, body {"kind": "Invites", "addresses": [...],
    "subjects": [...]}, read as the operator and trusted only when its current revision was written by the operator (writers.op_writer);
    it is the operator's alone (no grant: readable by nobody else). No list, an unreadable one, or any error: not invited.
    Mode "1" (everyone): always True. An added provider's subject is listed as "<issuer> <subject>": a bare one is the declared provider's."""
    if not cfg.get("invited_only"): return True
    iss = config.issuer_of(cfg)
    return listed(addr, "%s %s" % (iss, sub) if iss else sub)


def listed(addr, sub):
    """the address or the provider's subject is on the operator's invite list itself, whatever the open sign-in mode (invited's read).
    An open person on the list may add an allow-list sign-in to their person (attach.attach_seen, step_up.kind_ok). Any fault: False"""
    try:
        op = records_keys.OPERATOR
        with transaction.tx(op) as c:
            r = c.execute("SELECT body, by FROM node WHERE id = %s AND core_may_see(id)", (records_keys.sid(INVITES_KEY),)).fetchone()
        if not r or not writers.op_writer(r[1]): return False
        b = json.loads(r[0])
        if not isinstance(b, dict): return False
        adds = {a.strip().lower() for a in b.get("addresses") or [] if isinstance(a, str)} if isinstance(b.get("addresses"), list) else set()
        subs = {x for x in b.get("subjects") or [] if isinstance(x, str) and x} if isinstance(b.get("subjects"), list) else set()
        return (isinstance(addr, str) and addr.lower() in adds) or (isinstance(sub, str) and sub in subs)
    except Exception: return False


def mode_of(cfg, addr, hd, open_signin):
    """-> "a" (the allow-list), "c" (an open person, only where the caller takes open persons) or None"""
    if admitted(cfg, addr, hd): return "a"
    return "c" if open_signin and open_person(cfg, addr, hd) else None


RATE: dict = {}   # open person sign-ins in this process: ("a", address) and ("n",) -> [times in the last minute]
REFUSED: dict = {"address": 0, "new": 0}   # open sign-ins refused for their rate in this process, by the rate reached
SAID: dict = {}   # the rate reached -> when its refusals were last logged


def writes_ok(cfg, person, n, count=False, at=None):
    """an open person's writes this minute, in this process: at most writes_minute ops (N times across N replicas). count: every op is
    counted the same and none refused (count mode, BRAIN_OPEN_BUDGET=count: records/budget.py). at: the time they are counted at, which
    writes_back names to give exactly these back"""
    with session.LOCK:
        now = time.time() if at is None else at; k = ("w", person)
        if len(RATE) > 100000:
            for x in [x for x, v in RATE.items() if not v or now - v[-1] > 60]: del RATE[x]
        v = [t for t in RATE.get(k, []) if now - t < 60]
        if len(v) + n > cfg["writes_minute"] and not count: RATE[k] = v; return False
        RATE[k] = v + [now] * n
        return True


def writes_back(person, n, at):
    """gives back n of the writes writes_ok counted for person at `at`, when what they were counted for was not done; another write
    of the same person counted meanwhile stays counted"""
    with session.LOCK:
        k = ("w", person); v = list(RATE.get(k, []))
        for _ in range(n):
            if at in v: v.remove(at)
        RATE[k] = v


def rate_ok(cfg, addr, new):
    """open person sign-ins: at most rate_address a minute per address; new persons at most rate_minute a minute in all (this process).
    A refusal is counted in REFUSED by the rate it reached, and the count is logged at most once a minute for each rate, outside the
    lock, never with the address"""
    said = None
    with session.LOCK:
        now = time.time()
        for k in [k for k, v in RATE.items() if not v or now - v[-1] > 60]: del RATE[k]
        if len(RATE) > 100000: RATE.clear()
        keys = [(("a", addr), cfg["rate_address"])] + ([(("n",), cfg["rate_minute"])] if new else [])
        ok = True
        for k, lim in keys:
            RATE[k] = [t for t in RATE.get(k, []) if now - t < 60]
            if len(RATE[k]) >= lim:
                why = "address" if k[0] == "a" else "new"; REFUSED[why] += 1; ok = False
                if now - SAID.get(why, 0.0) >= 60: SAID[why] = now; said = (why, REFUSED[why])
                break
        if ok:
            for k, _ in keys: RATE[k].append(now)
    if said:
        print("signin: open sign-ins are refused, %s reached; %d refused since this process started"
              % ("rate_address" if said[0] == "address" else "rate_minute", said[1]), flush=True)
    return ok


def open_id(operator, sub, iss=None):
    """an open person's person id, in its own namespace: an account that signs in through the allow-list and later as an open person
    (its domain off <HD>, its address renamed) is a new person with none of its earlier grants. iss: an added provider's issuer, in a
    namespace of its own (an issuer holds no space, so no two pairs of issuer and subject read the same)"""
    if iss: return str(uuid.uuid5(config.PERSON_NS, "issuer:%s %s %s" % (operator, iss, sub)))
    return str(uuid.uuid5(config.PERSON_NS, "open:%s:%s" % (operator, sub)))


def person_of(cfg, addr, sub, operator):
    """an admitted account: a person of its subject alone, the address <OPERATOR> names included; never the install root (None then)"""
    p = str(uuid.uuid5(config.PERSON_NS, "%s:%s" % (operator, sub)))
    return None if p == operator else p


ERASE_GENERATIONS = 100000


def generation(person, n):
    """the sign-in's n-th person id: its own (n = 1), then uuid5(PERSON_NS, "<id>#<n>")"""
    return person if n == 1 else str(uuid.uuid5(config.PERSON_NS, "%s#%d" % (person, n)))


def after_erase(person):
    """the person id to sign in as: the account's own or, once that was erased (its tombstone: erase.erased), the first id of its next
    generation that is not. So an erased account is never reused and a new sign-up starts empty. Only the generation signed in as is ever
    erased, so the erased ones are a prefix: a binary search finds the first live one in about 17 reads (so a sign-in that is deleted
    again and again keeps signing up). Nobody signs in as the install root: None. None past the bound too."""
    if person == records_keys.OPERATOR: return None
    if not erase.erased(person): return person
    lo, hi = 1, ERASE_GENERATIONS + 1                 # generation lo is erased; the first live one is in (lo, hi]
    if erase.erased(generation(person, hi)): return None
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if erase.erased(generation(person, mid)): lo = mid
        else: hi = mid
    return generation(person, hi)
