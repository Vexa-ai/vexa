"""states.py · illegal states and the ETA, computed from the Types' own data.
Pure code: no reads, no writes, no clock. The worker's fixed actions check_states and record_eta (worker.py) feed it what they read;
a dry-run tool feeds it what it read from production. The rules are data in the Types:
an item Type's derived.broken / derived.path, a group Type's derived.eta (its owner declares them). The kit's vx.broken
and vx.pathOf compute the same in the browser.

  rules_of(type), terms_of(type)         -> the broken rules a Type declares, and the words they read (derived.broken.terms)
  broken(types, item, now)               -> ([{rule, text, evidence}], [rule ids not read]): each rule runs the test it names (TESTS)
                                            with its own parameters; no rule id, kind, stage or link code is written in this file
  decide_findings(facts, breaks, now)      -> (new findings, resolved) for one node: once per break
  path_of(type, cards, goal, ...)        -> the kit's vx.pathOf model (the parts the ETA reads)
  eta_step(...)                          -> the eta / eta_slip / pace_alarm / resolved facts to write for one group

An item (one node of a Type that declares derived.broken, as read):
  {key, kind, f: body, updated_at, rev, waits_on: None | [{key, kind, <the end Type's state field>, <its end_fields>, answered}],
   waited_on_by: None | int, in_kinds: [kinds it is linked "in"], of_kinds: None | [the group kinds it is a member of, each by its own terms.groups[kind].members link],
   facts: None | [{id, kind, at, body, source}], answered: None | bool}
None means "not read": a rule that needs it is reported not read, never broken (nothing is guessed)."""
import datetime, hashlib, json, re
import states_broken, states_items, states_path, states_readings, states_unstick

DEFAULT_UNITS = {"min": 1, "m": 1, "minute": 1, "minutes": 1, "h": 60, "hour": 60, "hours": 60, "d": 1440, "day": 1440, "days": 1440,
                 "w": 10080, "week": 10080, "weeks": 10080}
DEFAULT_DURATION = ["takes", "estimate", "hold"]
OWN_SOURCES = ("automation:check_states",)
NUM = re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]+)", re.I)
TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{1,2}|\dx|x)(?::(\d{2})(?:\.(\d+))?)?)?(Z|[+-]\d{2}:\d{2})?$")


# ---- small readers ------------------------------------------------------------------------------------------------------
def ms(s):
    """an ISO time -> epoch milliseconds; "12:2xZ" (a minute known to ten) reads as 12:20Z; anything else -> None"""
    if not isinstance(s, str): return None
    m = TIME.match(s.strip())
    if not m: return None
    y, mo, d, h, mi, se, frac, tz = m.groups()
    mi = (mi or "0").replace("x", "0")
    try:
        t = datetime.datetime(int(y), int(mo), int(d), int(h or 0), int(mi), int(se or 0), int((frac or "0")[:6].ljust(6, "0")),
                              tzinfo=datetime.timezone.utc)
    except ValueError: return None
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        t -= sign * datetime.timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6]))
    return t.timestamp() * 1000.0


def iso(t):
    """epoch ms -> "YYYY-MM-DDTHH:MMZ" (the minute; floor)"""
    return datetime.datetime.fromtimestamp(int(t // 60000) * 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def empty(v): return v is None or v == "" or v == [] or v == {}


def stage_of(f): return str((f or {}).get("stage") or (f or {}).get("state") or "")


def minutes(v, units=None):
    """vx.pathMinutes: a number is minutes; a string's first number and unit; anything else None (never guessed)"""
    U = units or DEFAULT_UNITS
    if isinstance(v, bool): return None
    if isinstance(v, (int, float)): return float(v) if v >= 0 and v == v and v not in (float("inf"),) else None
    if not isinstance(v, str): return None
    m = NUM.search(v)
    if not m: return None
    u = U.get(m.group(2).lower())
    return float(m.group(1)) * u if u else None


def fact_kind(x):
    b = x.get("body") if isinstance(x.get("body"), dict) else {}
    return str(x.get("kind") or b.get("kind") or "")


def answer_of(facts, rev, updated_at):
    """vx.answerOf: the newest answer fact at the current revision (rev_seen equals it, or no older than the revision's time)"""
    a = [x for x in facts or [] if fact_kind(x) == "answer"]
    if not a: return None
    a.sort(key=lambda x: ms(x.get("at")) or 0, reverse=True)
    x = a[0]; b = x.get("body") if isinstance(x.get("body"), dict) else {}
    if b.get("rev_seen") is not None and rev is not None: ok = str(b["rev_seen"]) == str(rev)
    else:
        fa, ra = ms(x.get("at")), ms(updated_at)
        ok = fa is not None and ra is not None and fa >= ra
    return x if ok else None


def at_path(obj, dotted):
    for seg in dotted.split("."):
        if not isinstance(obj, dict) or seg not in obj: return None
        obj = obj[seg]
    return obj


# ---- illegal states: a rule interpreter over the Types' data ----------------------------------------------------------------
# A Type declares derived.broken {terms, rules}. terms are the words the rules read (no word of a package is written here):
#   state      [field, ...]  the body field(s) holding the state, the first one present wins; an end carries it under the first name
#   closed     [state, ...]  a waits_on end in one of these holds nothing open
#   done       [state, ...]  an end that lets the waiter start (absent: "not open" lets it start)
#   dropped    [state, ...]  an end gone from the graph (it waits on nothing; nothing it waits on counts)
#   answered_closes  true    an answered end holds nothing open
#   asked      [state, ...]  the states of an end that is asked (not only written down)
#   waiting    state         the side state of a card that waits (derived.ready)
#   returns    {side state: field}  the field holding the main stage a side state returns to
#   also       [kind, ...]   other kinds read with this Type
#   ends       [kind, ...]   the kinds of the other Types a card waits on (their Types are read too)
#   groups     {kind: {members: link name, reach: [link names], goal, incidents, nested}}  the nodes that hold items: members is the
#              link an item is in it by; goal: its waits_on are a path's goal; incidents: the rule over findings lands there;
#              nested: groups are members of it (their own items are read too)
#   for_field  field         a body field naming the group an item is for (read beside its links)
#   as_step    {open, closed} an end of this Type drawn on the path as a step in these stages
#   end_fields [field, ...]  more body fields an end of this Type carries
#   links      {waits_on, in, part_of: link kind codes}
#   move_order [rule id, ...] the order in which the rules' moves_to are taken (one move per card per pass)
#   leaves     {side state: {signs: rule id, reaction: fact kind, no_heartbeat_after: [rule id]}}
#   watch      [{type, via, dir?}]  nodes linked to an item or a group by links[via] (dir out by default) whose Type (applies_to
#              {kind, where}) is named: check_states judges them by that Type's own rules (`holds` rules run without terms)
# Each rule names its test (one of TESTS below) and that test's parameters. A rule whose test this code does not know, or whose Type
# has no terms, is "not read": never broken, never guessed.

def ends_known(types, t):
    """the Type has terms and every kind its terms.ends names has a Type with terms (else nothing it waits on can be judged)"""
    T = terms_of(t)
    return bool(T) and all(terms_of(types.get(k)) for k in T.get("ends") or [])


def broken_of(t):
    return ((t or {}).get("derived") or {}).get("broken") or {}


def rules_of(t):
    return [r for r in broken_of(t).get("rules") or [] if isinstance(r, dict) and isinstance(r.get("id"), str)]


def terms_of(t):
    x = broken_of(t).get("terms")
    return x if isinstance(x, dict) else {}


def with_aliases(types):
    """{kind: Type} plus each Type's terms.also kinds pointing at the same Type"""
    out = dict(types or {})
    for _k, t in list(out.items()):
        for a in terms_of(t).get("also") or []:
            out.setdefault(a, t)
    return out


def state_in(terms, f):
    """the state of a body by its Type's terms (the first state field present), "" when none"""
    for k in terms.get("state") or []:
        v = (f or {}).get(k)
        if v: return str(v)
    return ""


def main_stages(card_type):
    T = terms_of(card_type); C = set(T.get("closed") or [])
    return [s.get("name") for s in (card_type or {}).get("stages") or [] if isinstance(s, dict) and s.get("name") and s.get("name") not in C]


def _end_state(types, w):
    T = terms_of(types.get(w.get("kind")))
    k = (T.get("state") or [None])[0]
    return None if k is None else w.get(k)


def _end_open(types, w):
    T = terms_of(types.get(w.get("kind")))
    if not T: return False                                    # an end no Type's terms describe holds nothing open
    if T.get("answered_closes") and w.get("answered"): return False
    return str(_end_state(types, w) or "") not in (T.get("closed") or [])


def _end_lets_start(types, w):
    T = terms_of(types.get(w.get("kind")))
    if not T: return True
    if T.get("done") is not None: return _end_state(types, w) in T["done"]
    return not _end_open(types, w)


def _open_waits(types, item):
    """the keys of the waits_on ends still open, None not read"""
    ws = item.get("waits_on")
    if ws is None: return None
    return [w["key"] for w in ws if _end_open(types, w)]


def _ready(types, item):
    """derived.ready: in the waiting side state, waits_on read (at least one) and nothing open"""
    T = terms_of(types.get(item.get("kind")))
    ow = _open_waits(types, item)
    return T.get("waiting") is not None and state_in(T, item.get("f")) == T["waiting"] and ow is not None and len(item.get("waits_on") or []) > 0 and not ow


def startable(types, item):
    """every waits_on end lets it start: it could run now (None: not read)"""
    ws = item.get("waits_on")
    if ws is None: return None
    return all(_end_lets_start(types, w) for w in ws)


def _group_kinds(r):
    """applies.member_of: the kinds of group an item must belong to (of_kinds) for r to apply; one kind or a list"""
    m = (r.get("applies") or {}).get("member_of")
    return [m] if isinstance(m, str) else (m or [])


def _applies(types, r, item):
    a = r.get("applies") or {}
    if a.get("kind") and a["kind"] != item.get("kind"): return False
    f = item.get("f") or {}
    st = state_in(terms_of(types.get(item.get("kind"))), f)
    if not states_broken.applies_state(types, a, item, st): return False
    if a.get("in") and a["in"] not in (item.get("in_kinds") or []): return False
    mo = _group_kinds(r)
    if mo and not set(mo) & set(item.get("of_kinds") or []): return False   # not read: broken() reports it not read
    w = r.get("applies_where")
    if isinstance(w, dict) and not all(k in f and f[k] == v and type(f[k]) is type(v) for k, v in w.items()): return False
    return True


def is_hb(hb, kind, ev):
    """a heartbeat (a heartbeat is not work): a kind in hb.kinds, or an event fact whose event is in hb.events"""
    return bool(hb) and (kind in (hb.get("kinds") or []) or (kind == "event" and str("" if ev is None else ev) in (hb.get("events") or [])))


def moved_at(item, kinds, hb=None):
    """(time, source) of the newest movement: last_event, the row's last_fact, or a fact of kinds, heartbeats (hb) left out;
    (None, None) when nothing moved; None when no facts were read and the row says nothing of last_fact (not read)"""
    f = item.get("f") or {}
    best, src = states_broken.own_move(f, hb)
    facts = item.get("facts")
    if facts is None and "last_fact" not in f: return None
    K = set(kinds or [])
    for x in facts or []:
        if states_broken.newer_fact(x, K, hb, best): best, src = ms(x["at"]), {"fact": x.get("id"), "kind": fact_kind(x), "at": x.get("at")}
    return best, src


def lf_event(lf):
    """the event of a row's last_fact: the core's shape {id, body, ...} (body.event), else the kit's vx.lastFact shape (label)"""
    b = lf.get("body") if isinstance(lf.get("body"), dict) else None
    return b.get("event") if b and b.get("event") is not None else lf.get("label")


def hb_in(item, hb, lim, now):
    """the newest heartbeat within lim ms, or None"""
    if not hb: return None
    b = states_broken.hb_own(item.get("f") or {}, hb)
    for x in item.get("facts") or []:
        t = ms(x.get("at"))
        if t is not None and is_hb(hb, fact_kind(x), states_broken.x_event(x)) and (b is None or t > b): b = t
    return b if b is not None and now - b <= lim else None


def _silent(item, r, now):
    """-> evidence when nothing moved for more than r.minutes (the last edit counts when nothing moved), None when it moved,
    "not read" when it cannot be told"""
    m = moved_at(item, r.get("kinds"), r.get("heartbeat"))
    if m is None: return "not read"
    best, src = m
    if best is None: best, src = ms(item.get("updated_at")), {"no_movement": True, "edited": item.get("updated_at")}
    if best is not None and now - best > float(r.get("minutes") or 30) * 60000: return dict(src, minutes_since=int((now - best) // 60000))
    return None


def _answered(item):
    if item.get("answered") is not None: return bool(item["answered"])
    if item.get("facts") is None: return None
    return answer_of(item["facts"], item.get("rev"), item.get("updated_at")) is not None


NR, SKIP = object(), object()       # a test's answers besides evidence: "not read" and "does not hold"


def _pred(types, item, name):
    """a named predicate a rule's `requires` lists: None not read, falsy does not hold"""
    if name == "no_open_waits":
        ow = _open_waits(types, item)
        return None if ow is None else not ow
    if name == "startable": return startable(types, item)
    if name == "critical": return item.get("critical")
    if name == "ready": return _ready(types, item)
    return None                                               # a predicate this code does not know: not read


def _adds(types, item, names):
    """the values a rule's evidence_adds names, in that order"""
    out = {}
    for n in names or []:
        if n == "stage":
            T = terms_of(types.get(item.get("kind")))
            out[(T.get("state") or [n])[0]] = state_in(T, item.get("f"))
        elif n == "ready": out[n] = _ready(types, item)
        elif n == "critical": out[n] = item.get("critical")
        elif n == "startable": out[n] = startable(types, item)
    return out


def t_empty_all(types, t, r, item, now):
    """every field in r.fields is empty -> {stage, field: value, ...}"""
    f = item.get("f") or {}; fs = r.get("fields") or []
    if fs and all(empty(f.get(x)) for x in fs):
        return dict(_adds(types, item, ["stage"]), **{x: None for x in fs})
    return SKIP


def t_silent(types, t, r, item, now):
    """r.requires all hold, then nothing moved (r.kinds) for over r.minutes; r.when_heartbeat: absent (no heartbeat within the
    minutes) or present (a heartbeat within them, added as heartbeat); r.evidence_adds named values added"""
    for p in r.get("requires") or []:
        v = _pred(types, item, p)
        if v is None: return NR
        if not v: return SKIP
    x = _silent(item, r, now)
    if x == "not read": return NR
    if not x: return SKIP
    mode = r.get("when_heartbeat")
    if mode:
        hb = hb_in(item, r.get("heartbeat"), float(r.get("minutes") or 30) * 60000, now)
        if mode == "absent" and hb is not None: return SKIP
        if mode == "present":
            if hb is None: return SKIP
            x = dict(x, heartbeat=iso(hb))
    return dict(x, **_adds(types, item, r.get("evidence_adds")))


def t_wait_state(types, t, r, item, now):
    """in the waiting side state: nothing open to wait on, or r.field (the main stage it came from) not a main stage"""
    f = item.get("f") or {}
    main = main_stages(t)
    wf = f.get(r.get("field"))
    bad_from = not (isinstance(wf, str) and wf in main)
    op = _open_waits(types, item)
    if op is None:
        if bad_from: return {r.get("field"): wf, "main_stages": main}
        return NR
    if not op or bad_from:
        ev = {"open_waits_on": op, "waits_on": [w["key"] for w in item["waits_on"]]}
        if bad_from: ev.update({r.get("field"): wf, "main_stages": main})
        return ev
    return SKIP


def t_flag_without_ask(types, t, r, item, now):
    """r.field set while no end of kind r.end_kind is asked (its Type's terms.asked) and unanswered"""
    f = item.get("f") or {}
    if empty(f.get(r.get("field"))): return SKIP
    ws = item.get("waits_on")
    if ws is None: return NR
    ek = r.get("end_kind"); ET = terms_of(types.get(ek)); sk = (ET.get("state") or [None])[0]
    asked = ET.get("asked") or []
    op = [w["key"] for w in ws if w.get("kind") == ek and str(w.get(sk) or "") in asked and not w.get("answered")]
    if op: return SKIP
    return {r.get("field"): f.get(r.get("field")),
            r.get("evidence_key") or "ends": [{"key": w["key"], sk: w.get(sk), "answered": bool(w.get("answered"))} for w in ws if w.get("kind") == ek]}


def t_has_waits(types, t, r, item, now):
    """holds waits_on links -> {waits_on: keys}"""
    ws = item.get("waits_on")
    if ws is None: return NR
    return {"waits_on": [w["key"] for w in ws]} if ws else SKIP


def t_nothing_waits(types, t, r, item, now):
    """nothing of the kinds r.waiters (not dropped) waits on it -> {waited_on_by: 0}; no waiters named: not read"""
    by = item.get("waiters_by_kind")
    if not r.get("waiters") or by is None: return NR
    n = sum(by.get(k, 0) for k in r["waiters"])
    return {"waited_on_by": 0} if n == 0 else SKIP


def t_open_waits_not_waiting(types, t, r, item, now):
    """open waits_on outside the waiting side state. At r.any_open (or ready): any open end. At r.fresh_ok (building ahead): any open
    end but the stage's own gate (r.own_gate {stage: [r.gate_field values]}), legal while a step (r.kinds) is fresh. At any other
    stage: an open end of an asked kind other than the own gate, legal while a step is fresh"""
    ws = item.get("waits_on")
    if ws is None: return NR
    T = terms_of(types.get(item.get("kind")))
    st = state_in(T, item.get("f"))
    if st in (r.get("any_open") or []) or _ready(types, item): op = _open_waits(types, item)
    else:
        op = states_broken.open_free(types, item, r, ws, st, now)
        if op is NR: return NR
    return {(T.get("state") or ["stage"])[0]: st, "ready": _ready(types, item), "open_waits_on": op} if op else SKIP


def t_recent_claim(types, t, r, item, now):
    """nothing open, and a fact of r.kinds (or an event fact of r.events) within r.minutes -> {claim, kind, at}"""
    ow = _open_waits(types, item)
    if ow is None or item.get("facts") is None: return NR
    if ow: return SKIP
    K, E = set(r.get("kinds") or []), set(r.get("events") or [])
    lim = float(r.get("minutes") or 30) * 60000
    live = [x for x in item["facts"] if ms(x.get("at")) is not None and now - ms(x["at"]) <= lim and
            (fact_kind(x) in K or (fact_kind(x) == "event" and (x.get("body") or {}).get("event") in E))]
    if not live: return SKIP
    x = max(live, key=lambda y: ms(y["at"]))
    return {"claim": x.get("id"), "kind": fact_kind(x), "at": x.get("at")}


def t_field_present(types, t, r, item, now):
    """r.field is set -> {<field>_text: its first 120 characters}"""
    v = (item.get("f") or {}).get(r.get("field"))
    return SKIP if empty(v) else {"%s_text" % r.get("field"): str(v)[:120]}


def t_list_lacks(types, t, r, item, now):
    """r.field (an object or a list of them) has no entry with every key in r.keys set -> {field: value}"""
    f = item.get("f") or {}; v = f.get(r.get("field"))
    ul = v if isinstance(v, list) else ([v] if isinstance(v, dict) else [])
    ks = r.get("keys") or []
    if any(isinstance(u, dict) and all(not empty(u.get(k)) for k in ks) for u in ul): return SKIP
    return {r.get("field"): v}


def t_answered_open(types, t, r, item, now):
    """an answer fact at the current revision while the state is still one r.applies names -> {state, answer, answered_at}"""
    a = _answered(item)
    if a is None: return NR
    if not a: return SKIP
    x = answer_of(item.get("facts"), item.get("rev"), item.get("updated_at")) if item.get("facts") is not None else None
    sk = (terms_of(t).get("state") or ["state"])[0]
    return {sk: (item.get("f") or {}).get(sk), "answer": (x or {}).get("id"), "answered_at": (x or {}).get("at")}


def t_over_budget(types, t, r, item, now):
    """not answered, and past its start (r.start_field, else the first fact of r.kinds) plus its budget (r.budget_field, else
    r.budget_default)"""
    an = _answered(item)
    if an is None: return NR
    if an: return SKIP
    f = item.get("f") or {}
    start, src = ms(f.get(r.get("start_field"))), r.get("start_field")
    if start is None:
        facts = item.get("facts")
        if facts is None: return NR
        K = set(r.get("kinds") or [])
        ts = [ms(x.get("at")) for x in facts if fact_kind(x) in K and ms(x.get("at")) is not None]
        if ts: start, src = min(ts), "first step fact"
    if start is None: return SKIP                                # not started: no budget runs yet
    bud = minutes(f.get(r.get("budget_field")))
    if bud is None: bud = minutes(r.get("budget_default")) or 15.0
    if now - start > bud * 60000:
        return {"started": iso(start), "from": src, "budget_min": bud, "minutes_since": int((now - start) // 60000)}
    return SKIP


def t_required(types, t, r, item, now):
    """each r.required {field, when?: {field, in: a path of this Type | values}} present -> {missing: [...]}"""
    f = item.get("f") or {}; miss = []
    for q in r.get("required") or []:
        w = q.get("when")
        if w:
            lst = at_path(t, w.get("in") or "") if w.get("in") else w.get("values")
            if not isinstance(lst, list) or f.get(w.get("field")) not in lst: continue
        if empty(f.get(q.get("field"))): miss.append(q.get("field"))
    return {"missing": miss} if miss else SKIP


def self_rules(t):
    """a copy of Type t whose derived.broken holds only its `holds` rules (they read the node alone), and no terms (no move, no unstick)"""
    t = dict(t or {}); d = dict(t.get("derived") or {})
    d["broken"] = {"rules": [r for r in rules_of(t) if "holds" in r]}
    t["derived"] = d
    return t


# ---- generic terms a rule's `holds` expression reads (no named operator for a Type's rule) ------------------
# A rule may carry `holds`, an expression over evaluate's ops (+ - * / min max round, and gt ge lt le, 1 or 0) whose leaves are:
#   "now"                              now, in minutes
#   {"field": <body field>}            the item's own body field (any value; a number where a number is needed); a text that is a
#                                      time (RFC 3339, as ms() reads it) is that time in minutes, so `now` compares with it
#   {"newest": {edit?, not_kinds?, not_sources?}}  the newest confirming time on the node, in minutes: its last edit (edit: true)
#                                      and its newest fact, leaving out the kinds and sources named, the sweep's own sources
#                                      (OWN_SOURCES) and anything the sweep's identities wrote (edits, links, facts)
#   {"newest_of": {...}}               the same, as evidence: which fact or edit it was
#   {"lookup": {in, key, field, only?}} a value from a map of the item's own Type: at path `in`, {default, states} merged by the
#                                      body field `key`, or the map itself as one entry (`only`: the map's list of keys it covers;
#                                      another key does not apply); then its `field`
# The rule holds when `holds` evaluates to a non-zero number; anything unreadable is "not read", a key the map leaves out is "does
# not hold". `evidence` maps names to such leaves or expressions. `quiet` {evidence, in}: a finding whose evidence field is in
# the list is shown on the node only (no claimable item, no escalation). No rule id, kind, state or minutes are in this code.
CMP = {"gt": lambda a: 1.0 if a[0] > a[1] else 0.0, "ge": lambda a: 1.0 if a[0] >= a[1] else 0.0,
       "lt": lambda a: 1.0 if a[0] < a[1] else 0.0, "le": lambda a: 1.0 if a[0] <= a[1] else 0.0}


def _newest(item, flt):
    """-> (minutes, source) or None (not read)"""
    flt = flt if isinstance(flt, dict) else {}
    facts = item["recent"] if "recent" in item else item.get("facts")
    if facts is None: return None
    nk = set(states_broken.strs(flt.get("not_kinds")))
    ns = OWN_SOURCES + tuple(states_broken.strs(flt.get("not_sources")))
    mine = set(item.get("sweep_writers") or ())
    best, src = None, None
    if flt.get("edit") and item.get("edited_by") not in mine:
        best, src = ms(item.get("updated_at")), {"edit": item.get("updated_at")}
    for x in facts:
        if str(x.get("source") or "").startswith(ns) or fact_kind(x) in nk or x.get("by") in mine: continue
        tm = ms(x.get("at"))
        if tm is not None and (best is None or tm > best): best, src = tm, {"fact": x.get("id"), "kind": fact_kind(x), "at": x.get("at")}
    return None if best is None else (best / 60000.0, src)


def term(e, t, item, now, depth=0):
    """a leaf or an expression -> its value; NR not readable; SKIP a key the map leaves out"""
    if depth > 32: return NR
    if e == "now": return now / 60000.0
    if isinstance(e, (bool, int, float)): return _num(e) if _num(e) is not None else NR
    if not isinstance(e, dict): return NR
    if "field" in e and len(e) == 1: return states_broken.term_field(e, item)
    if ("newest" in e or "newest_of" in e) and len(e) == 1:
        r = _newest(item, e.get("newest", e.get("newest_of")))
        return NR if r is None else (r[0] if "newest" in e else r[1])
    if "lookup" in e and len(e) == 1: return states_broken.term_lookup(e, t, item)
    if e.get("op") in OPS or e.get("op") in CMP: return states_broken.term_op(e, t, item, now, depth)
    return NR


def holds(t, r, item, now):
    """a `holds` rule -> evidence (it holds), None (it does not), NR (not read)"""
    v = term(r["holds"], t, item, now)
    if v is SKIP: return None
    if v is NR or _num(v) is None: return NR
    if not _num(v): return None
    ev = {}
    for k, x in (r.get("evidence") or {}).items() if isinstance(r.get("evidence"), dict) else []:
        y = term(x, t, item, now)
        if y is not NR and y is not SKIP: ev[k] = int(y) if isinstance(y, float) and y.is_integer() else y
    return ev or {"holds": True}


def quiet(t, rule_id, evidence):
    """the rule's `quiet` {evidence: <name>, in: [values]}: a finding whose evidence value is listed is shown on the node only"""
    r = next((x for x in rules_of(t) if x.get("id") == rule_id), None) or {}
    q = r.get("quiet") if isinstance(r.get("quiet"), dict) else {}
    return isinstance(evidence, dict) and isinstance(q.get("in"), list) and q.get("evidence") in evidence and evidence[q["evidence"]] in q["in"]


TESTS = {"empty_all": t_empty_all, "silent": t_silent, "wait_state": t_wait_state, "flag_without_ask": t_flag_without_ask,
         "has_waits": t_has_waits, "nothing_waits": t_nothing_waits, "open_waits_not_waiting": t_open_waits_not_waiting,
         "recent_claim": t_recent_claim, "field_present": t_field_present, "list_lacks": t_list_lacks, "answered_open": t_answered_open,
         "over_budget": t_over_budget, "required": t_required}


def broken(types, item, now):
    """the rules of item's Type that hold. types: {kind: Type} (terms.also kinds added here). -> (breaks, not_read)"""
    types = with_aliases(types)
    t = types.get(item.get("kind")) or {}
    out, nr = [], []
    known = ends_known(types, t)                               # no terms, or an end's Type without terms: never guessed, except
    if not known:                                              # `holds` rules: they read only the node itself
        nr = [r["id"] for r in rules_of(t) if not (r.get("applies") or {}).get("on") and "holds" not in r]
    for r in rules_of(t):
        if not known and "holds" not in r: continue
        if (r.get("applies") or {}).get("on"): continue          # a rule over findings, not an item (decide_incidents)
        if _group_kinds(r) and item.get("of_kinds") is None: nr.append(r["id"]); continue   # its groups not read: never guessed
        if not _applies(types, r, item): continue
        h = states_broken.judge(types, t, r, item, now)
        if h is NR: nr.append(r["id"])
        elif h is not None: out.append(h)
    return out, nr


def decide_findings(facts, breaks, now, source_prefix="automation:"):
    """once per break: -> (new [{rule, text, evidence, n}], resolved [{rule, finding}]). facts: the node's finding and resolved facts
    (any order) written by the action (source starting source_prefix, or any when it is None)"""
    mine = [x for x in facts or [] if fact_kind(x) in ("finding", "resolved") and (source_prefix is None or str(x.get("source") or "").startswith(source_prefix))]
    mine.sort(key=lambda x: (ms(x.get("at")) or 0, x.get("id") or 0))
    state, count = states_broken.state_of_facts(mine)
    now_rules = {b["rule"]: b for b in breaks}
    new = [dict(b, n=count.get(r, 0)) for r, b in now_rules.items() if not state.get(r)]
    res = [{"rule": r, "finding": x.get("id")} for r, x in state.items() if x and r not in now_rules and r != "pace_alarm"]
    return new, res


# ---- items from the brain's answers (GET /v1/node with ends=1) ----------------------------------------------------------
def body(n):
    b = n.get("body") if isinstance(n, dict) else None
    if isinstance(b, str):
        try: b = json.loads(b)
        except ValueError: return {}
    return b if isinstance(b, dict) else {}


def item_of(n, types, answered_by=None, facts_read=True, links_read=True):
    """one node as read (links with ends) -> an item, by the Types' terms (types: {kind: Type}). answered_by: {key: bool} for the
    ends read elsewhere"""
    types = with_aliases(types)
    b = body(n); ab = answered_by or {}
    T = terms_of(types.get(b.get("kind"))); L = T.get("links") or {}
    links = n.get("links") or []
    links_read = links_read and not n.get("links_next") and bool(L)   # links past the first answer are not read: never taken as whole
    wo = [states_items.end_of(l, types, ab) for l in links if l.get("kind") == L.get("waits_on") and l.get("dir") == "out"] if links_read else None
    win, byk = states_items.waited_on(links if links_read else [], L, types, states_items.waiters_of(types.get(b.get("kind"))))
    ins = states_items.in_kinds(links, L) if L else []
    G = states_items.group_links(T, L)
    ofk = states_items.of_kinds(links, G) if links_read else None   # not read: None
    facts = states_items.fact_dicts(n) if facts_read else None
    return {"key": n.get("id"), "kind": b.get("kind"), "f": b, "updated_at": n.get("at"), "rev": n.get("rev"), "waits_on": wo,
            "waited_on_by": win if links_read else None, "waiters_by_kind": byk if links_read else None, "in_kinds": ins, "of_kinds": ofk,
            "facts": facts, "answered": None}


# ---- the critical path: a port of the kit's vx.pathOf (vx-kit-path-js, Design 0.1.4/0.1.5) -------------------
PATH_DEFAULTS = {"human": {"field": "human", "marks": {"approval": "Approval", "act": "Act", "witness": "Witness"}, "budget": "15 min",
                           "ask_kinds": {"design OK": "approval", "deploy yes": "approval", "decision": "approval", "witness": "witness", "your act": "act"}},
                 "layers": {"field": "layer", "yes": [], "no_yes": [], "deploy_ask": "deploy yes"},   # the Type names its layers
                 "history": {"default": True}}


def path_rules(t):
    """vx.pathRules: the Type's derived.path over the kit's defaults (objects merged one level, as the kit does)"""
    p = (((t or {}).get("derived") or {}).get("path")) or {}
    d = p.get("duration") or {}
    hm = dict(PATH_DEFAULTS["human"], **(p.get("human") or {})); ly = dict(PATH_DEFAULTS["layers"], **(p.get("layers") or {}))
    return {"fields": d.get("fields") or DEFAULT_DURATION, "units": d.get("units") or DEFAULT_UNITS, "human": hm, "layers": ly,
            "history": p.get("history") if p.get("history") is not None else PATH_DEFAULTS["history"]}


def duration(t, f):
    R = path_rules(t); n = None
    for k in R["fields"]:
        x = minutes((f or {}).get(k), R["units"])
        if x is not None: n = (n or 0) + x
    return n


def path_of(t, cards, goal, goal_deps=None, all_=False, history=None, now=0.0, blocked=None, scope=None):
    """cards: [{key, f, updated_at, done, dropped, needs, request, deps: [keys] or None}] -> the model the ETA reads, computed as the
    kit computes it (same visits, same tie-breaks); history None = the kit's default (o.history !== false). blocked: R13 anchors."""
    R = path_rules(t); hist = history is not False
    by, keys = states_path.by_key(cards)
    err = {"cycle": [], "broken": [], "notRead": [], "layer": []}
    hf, HM, AK = R["human"].get("field") or "human", R["human"].get("marks") or {}, R["human"].get("ask_kinds") or {}
    MODS = states_path.mods_of(t)
    TD = terms_of(t).get("done"); DONE = set(str(x) for x in TD) if isinstance(TD, list) else set()   # no terms.done: no stage is last
    deps = states_path.deps_of(keys, by, err)
    in_cycle = states_path.cycles(keys, deps, err)
    dag = lambda k: states_path.dag(deps, in_cycle, k)
    W = {k: states_path.weight(by[k], t, DONE) for k in keys}
    linked = states_path.linked(keys, dag)
    GD = {x: 1 for x in goal_deps or [] if x in by}
    shown = lambda k: states_path.shown(by[k], linked.get(k), GD.get(k), all_, hist)
    succ = states_path.succ(keys, dag)
    kind = states_path.kinds(keys, by, deps, R, MODS, hf, HM, AK)
    HB = minutes(R["human"].get("budget"), R["units"]) or 0
    dur = lambda k: states_path.dur(t, by[k], kind[k], HB)
    dist, memo = states_path.longest(keys, by, dag, W)
    tl = states_path.tips(keys, shown, GD, succ)
    loose = states_path.loose(tl, by, GD) if goal_deps is not None else []
    cp, last = states_path.top_of(tl, by, dist)
    chain = []; x = last
    while x is not None: chain.insert(0, x); x = memo.get(x)
    es, ef, miss = states_path.schedule(keys, by, dag, dur, now, blocked)
    fin = states_path.goal_finish(keys, ef, shown)
    now_k = states_path.now_pick(chain, by, deps)
    your = states_path.your_time(chain, kind, by, R, HB)
    return {"keys": keys, "weight": W, "dist": dist, "cp": cp, "chain": chain, "ends": tl, "loose": loose, "start": es, "finish": ef,
            "goalFinish": fin, "missing": states_path.open_of(miss, by), "errors": err, "now": now_k, "kind": kind, "yourTime": your,
            "delivered": states_path.delivered_of(keys, by, scope, dur), "blocked": states_path.open_of([k for k in keys if k in (blocked or {})], by)}


def blocked_of(types, items, now):
    """derived.path.blocked: {key: the time its projection starts} for each item whose Type's rule with blocks_path holds the
    applies and startable test and is silent past the rule's limit"""
    types = with_aliases(types); out = {}
    for it in items:
        t = types.get(it.get("kind"))
        if not terms_of(t): continue
        r = next((x for x in rules_of(t) if x.get("blocks_path")), None)
        if not r or not ends_known(types, t) or not _applies(types, r, it): continue
        if not all(_pred(types, it, p) for p in r.get("requires") or []): continue
        m = moved_at(it, r.get("kinds"))
        if m is None: continue
        tt = m[0] if m[0] is not None else ms(it.get("updated_at"))
        if tt is not None and now - tt > float(r.get("minutes") or 10) * 60000: out[it["key"]] = tt
    return out


# ---- the ETA, its pace and the pace alarm --------------------------------------------------------------------------------
def scope_rows(t, cards):
    """the schedule's inputs, per card not Dropped: [key, minutes, sorted waits_on or None]"""
    return sorted([[c["key"], duration(t, c.get("f")), sorted(c["deps"]) if c.get("deps") is not None else None]
                   for c in cards if not c.get("dropped")], key=lambda r: r[0])


def scope_sha(t, cards):
    return hashlib.sha256(json.dumps(scope_rows(t, cards), separators=(",", ":"), sort_keys=True).encode()).hexdigest()


# ---- the calculator: an expression over named values, the Type's own data (derived.eta.*.formula) ------------------------------
# An expression is a number, a name (a value the recorder names: finish, prev_finish, at, prev_at, base; times in epoch minutes), or
# {"op": "+"|"-"|"*"|"/"|"min"|"max", "args": [expression, ...]} or {"op": "round", "args": [expression, digits]}. Anything else, an
# unknown name, a division by zero or a value that is not a finite number is None: the value is not computed (never guessed). Times are
# minutes from the previous reading (prev_at = 0). This is the only place the values are computed; the kit shows the facts it writes.
OPS = {"+": lambda a: sum(a), "-": lambda a: a[0] - sum(a[1:]) if len(a) > 1 else -a[0], "*": lambda a: _prod(a),
       "/": lambda a: a[0] / a[1] if len(a) == 2 and a[1] != 0 else None, "min": min, "max": max,
       "round": lambda a: round(a[0], int(a[1])) if len(a) == 2 else None}


def _prod(a):
    r = 1.0
    for x in a: r *= x
    return r


def _num(v):
    """a finite float, or None (bool, inf, nan and numbers too large for a float are not numbers here)"""
    if isinstance(v, bool) or not isinstance(v, (int, float)): return None
    try: f = float(v)
    except (OverflowError, ValueError): return None
    return f if f - f == 0 else None                         # inf - inf and nan - nan are nan


def evaluate(e, env, depth=0):
    """the value of expression e over env, a finite float, or None"""
    if depth > 32: return None
    if isinstance(e, (bool, int, float)): return _num(e)
    if isinstance(e, str): return _num(env.get(e))
    if isinstance(e, dict) and e.get("op") in OPS and isinstance(e.get("args"), list) and e["args"]:
        a = [evaluate(x, env, depth + 1) for x in e["args"]]
        if any(x is None for x in a): return None
        try: return _num(OPS[e["op"]](a))
        except (ValueError, ZeroDivisionError, TypeError, OverflowError): return None
    return None


def eta_rules(subject_type):
    """the subject's (a group Type's) derived.eta: slip_min, the pace and slip formulas, the alarm, the recorder's mark"""
    e = (((subject_type or {}).get("derived") or {}).get("eta")) or {}
    a = e.get("alarm") or {}; p = e.get("pace") or {}; sl = e.get("slip") or {}
    return {"slip_min": float(e.get("slip_min", 30)), "set_below": float(a.get("set_below", 0.8)), "clear_at": float(a.get("clear_at", 0.95)),
            "readings": int(a.get("readings", 2)), "min_minutes": float(a.get("min_minutes", 30)), "fact_kinds": p.get("fact_kinds") or ["answer"],
            "cite_keys": p.get("cite_keys") or ["answer", "answers", "answer_fact", "approved_by"],
            "pace": p.get("formula"), "slip": sl.get("formula"), "mark": _mark(e.get("mark"))}


MARK_KEYS = ("by",)          # the only key a mark may set: who computed it; never a key the recorder writes or any approval reads


def _mark(m):
    """derived.eta.mark: plain values on MARK_KEYS only (a mark cannot change a fact's kind or numbers, nor cite an approval)"""
    if not isinstance(m, dict): return {}
    return {k: m[k] for k in MARK_KEYS if isinstance(m.get(k), str) and m[k]}


def _pace(R, fin, pe, now, pat):
    """the Type's pace formula over finish, prev_finish, at, prev_at (minutes); None when it has none or cannot compute"""
    if R["pace"] is None: return None
    return evaluate(R["pace"], {"finish": (fin - pat) / 60000.0, "prev_finish": (pe - pat) / 60000.0, "at": (now - pat) / 60000.0, "prev_at": 0.0})


def _cites(x, R):
    b = x.get("body") if isinstance(x.get("body"), dict) else {}
    return fact_kind(x) in R["fact_kinds"] or any(k in b for k in R["cite_keys"])


def eta_step(card_type, subject_type, cards, subject_facts, now, goal=None, goal_deps=None, all_=False, owner="", cards_facts=None,
             blocked=None, scope=None):
    """one reading for one group (its Type's derived.eta). subject_facts: its facts (eta, eta_slip,
    pace_alarm, resolved, answer, any order); cards_facts: {key: facts} for the approved-scope test.
    -> ([fact bodies to write, in order], {field: value} for the subject's body, the model)"""
    R = eta_rules(subject_type)
    now = ms(iso(now))                                          # the minute the facts store: every value is computed from it
    M = path_of(card_type, cards, goal, goal_deps, all_, None, now, blocked, scope)
    fin = M["goalFinish"]; fin = None if fin is None else ms(iso(fin))
    sr = scope_rows(card_type, cards); sha = scope_sha(card_type, cards)
    sf = sorted([x for x in subject_facts or [] if isinstance(x.get("body"), dict)], key=lambda x: (ms(x.get("at")) or 0, x.get("id") or 0))
    ers, prev, pb, pe, pat = states_readings.last_reading(sf)
    alarm = states_readings.open_alarm(sf)
    out, fields = [], {}
    wall = (now - pat) / 60000.0 if pat is not None else None
    if not states_readings.moved(prev, fin, pe, pb, sha): return states_readings.held(R, alarm, fin, pe, pat, wall, now), fields, M      # the ETA held: pace since the last reading, no eta fact
    # what changed since the last reading: cards added, sized up or re-linked (scope); else the cards that should be running (execution)
    cause = "scope" if prev is None or pb.get("scope_sha") != sha else "execution"
    by = {c["key"]: c for c in cards}
    named = states_readings.named(cause, sr, prev, pb, M, by, now)
    base = states_readings.base_of(prev, pb, fin)
    b = states_readings.reading_fact(M, now, fin, base, cause, named, sha, sr)
    approved = states_readings.approved_id(R, prev, pat, subject_facts, cards_facts) if prev and cause == "scope" else None
    if approved is not None: b["approved"] = approved
    elif states_readings.speed_due(prev, fin, pe, wall): states_readings.set_speed(R, b, fin, pe, now, pat, pb)
    sp = states_readings.slip_of(R, fin, base, b, cause, named)
    b.update(R["mark"]); out.append(b)
    out.extend(states_readings.slip_facts(R, sp, b, cause, named))
    out.extend(states_readings.alarm_facts(R, ers, b, alarm, owner))
    return out, states_readings.reading_fields(b, sp), M


# ---- the rule over findings: a finding nobody reacts to becomes an incident (a rule with applies.on "findings") -------------
def incident_rule(card_type):
    for r in rules_of(card_type):
        if (r.get("applies") or {}).get("on") == "findings" and r.get("test") == "no_reaction": return r
    return None


def decide_incidents(card_type, watched, now, incidents):
    """watched: [{id (fact id), node, at, rule, owner, facts (the node's facts, for reactions)}] = the open pace alarms and the open
    findings on critical-path cards; incidents: the incident facts already on the group. -> incident bodies to write (once each)"""
    r = incident_rule(card_type)
    if not r or not terms_of(card_type): return []
    lim = float(r.get("minutes") or 15)
    rk = (r.get("reaction") or {}).get("fact") or "reaction"
    done = {(x.get("body") or {}).get("finding") for x in incidents or [] if fact_kind(x) == "incident"}
    out = []
    for w in watched:
        if w["id"] in done: continue
        t = ms(w.get("at"))
        if t is None or now - t <= lim * 60000: continue
        reacted = any(fact_kind(x) == rk and (x.get("body") or {}).get("finding") == w["id"] for x in w.get("facts") or [])
        if reacted: continue
        out.append({"kind": "incident", "rule": r["id"], "finding": w["id"], "found": w.get("rule"), "on": w["node"],
                    "minutes": int((now - t) // 60000), "owner": w.get("owner") or "", "text": r.get("text"), "at": iso(now)})
    return out


# ---- moves: the rules that move a card (derived.broken rules[].moves_to, in terms.move_order) -------------------------------
def decide_move(card_type, item, breaks):
    """-> {to, rule, set: {field: value}} or None: the one legal move the breaks call for, by the Type's lifecycle"""
    T = terms_of(card_type)
    if not T: return None
    f = item.get("f") or {}; cur = state_in(T, f)
    if cur in (T.get("closed") or []): return None
    main = main_stages(card_type); ret = T.get("returns") or {}
    mv = {r["id"]: r.get("moves_to") for r in rules_of(card_type) if r.get("moves_to")}
    have = {b["rule"] for b in breaks}
    sk = (T.get("state") or ["stage"])[0]
    for rid in T.get("move_order") or []:
        to = mv.get(rid)
        if rid not in have or not to or to == cur: continue
        st = {sk: to}
        if to in ret:                                             # a side state remembers the main stage it returns to
            back = cur if cur in main else f.get(ret.get(cur)) if cur in ret else None
            if not back: return None                              # no main stage to return to: never guessed
            st[ret[to]] = back
        return {"to": to, "rule": rid, "set": st}
    return None


def decide_unstick(card_type, item, now):
    """a side state in terms.leaves -> the main stage it returns to (terms.returns), on a sign of life newer than the move into it: a
    step fact (the kinds of the rule leaves.signs names), a reaction fact, or a heartbeat (that rule's heartbeat) unless the move was
    made by a rule in leaves.no_heartbeat_after (a heartbeat is not work). The sweep's own facts never count."""
    T = terms_of(card_type)
    f = item.get("f") or {}; cur = state_in(T, f)
    lv = (T.get("leaves") or {}).get(cur)
    if not isinstance(lv, dict) or item.get("facts") is None: return None
    fld = (T.get("returns") or {}).get(cur)
    back = f.get(fld) if fld else None
    if back not in main_stages(card_type): return None
    sr = next((x for x in rules_of(card_type) if x["id"] == lv.get("signs")), {}) or {}
    K, HB = set(sr.get("kinds") or []), sr.get("heartbeat") or {}
    rk = lv.get("reaction")
    t0, why = states_unstick.entered(item, cur)
    live = [x for x in item["facts"] if ms(x.get("at")) is not None and t0 is not None and ms(x["at"]) > t0 and states_unstick.alive(x, rk, HB, why, lv, K)]
    if not live: return None
    x = max(live, key=lambda y: ms(y["at"]))
    sk = (T.get("state") or ["stage"])[0]
    return {"to": back, "rule": "%s.leaves" % cur, "set": {sk: back, fld: None}, "by": {"fact": x.get("id"), "kind": fact_kind(x), "at": x.get("at")}}
