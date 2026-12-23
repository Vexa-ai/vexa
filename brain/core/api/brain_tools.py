"""brain_tools.py · the brain_* MCP tools chats already use (the Paris brain's names and inputs: brain_whoami, brain_search, brain_object,
brain_fact, brain_link, brain_document_upsert, brain_document_edit, brain_card), so a chat moved from Paris to this brain keeps its
habits. Each is a thin adapter over the generic calls (server.whoami, reads.search, get_node, write) with the caller's own identity:
no rule lives here, a refusal is the core's own answer, and a tool can do nothing the caller could not do with the generic calls.

Addressing: id_or_key is a node id, or a key (yours, your groups', else the operator's): core_key_find, aliases first
(seed and moved content are the operator's). Link kinds: member/see/change/same-as/in/owned_by/keeps, a number >= 100, or a name a setup landed
on "all" declares in its LinkKind records (core_link_names(), step 54); the core itself knows no names.
Body shape (as the Paris move wrote it): {"kind": <type>, "name": ..., "text": ..., <fields>}; a Document also has doc_kind.
"""
import json, os, uuid

S = None   # the server module


def _id(x):
    try: return str(uuid.UUID(str(x)))
    except ValueError: return None


def _body(b):
    if isinstance(b, dict): return b
    try: d = json.loads(b) if isinstance(b, str) else None
    except ValueError: d = None
    return d if isinstance(d, dict) else {"text": b} if isinstance(b, str) else {}


def resolve(me, ref):
    """an id, or a key (yours, your groups', then the operator's; aliases first: core_key_find) -> a node the caller may see; else 404"""
    if not isinstance(ref, str) or not ref.strip(): raise S.Fail(400, "id_or_key is required")
    if _id(ref):
        if S.may_see(me, _id(ref)): return _id(ref)
    else:
        c = S.key_find(me, ref)
        if c: return c
    raise S.Fail(404, "not found: no node you may see has this id or key", ref=ref)


def view(n):
    """a node (get_node's answer, or a row) -> the Paris-like object: id, type, key, name, revision, fields, body text"""
    b = _body(n.get("body"))
    paris = b.get("paris") if isinstance(b.get("paris"), dict) else {}
    fields = {k: v for k, v in b.items() if k not in ("kind", "name", "title", "text", "paris")}
    return {"id": str(n.get("id")), "type": b.get("kind"), "key": b.get("key") or paris.get("key"), "name": b.get("name") or b.get("title"),
            "revision": n.get("rev"), "fields": fields, "body": b.get("text")}


def link_names():
    """{code: name} from the LinkKind records the setups landed on "all" carry (core_link_names(), step 54); {} before step 54"""
    try:
        with S.tx(S.ALL) as c:
            if not c.execute("SELECT to_regprocedure('core_link_names()') IS NOT NULL").fetchone()[0]: return {}
            return {int(a): b for a, b in c.execute("SELECT code, name FROM core_link_names()").fetchall()}
    except S.psycopg.Error as exc: raise S.Fail(503, "busy, retry") from exc


def link_kind(me, k):
    """a core kind, a number >= 100, or a declared link name (core_link_names) -> the kind the core takes. The one resolver for brain_link and
    for batch link/unlink (server.kind_named), read as "all". A name stands only for a number >= 100, never for member, see,
    change, same-as or in: a name cannot reach a grant, and a declared tool's step checks see the number it stands for."""
    try: return S.kind_of(k)
    except S.Fail: pass
    if not isinstance(k, str): raise S.Fail(400, "unknown link kind %r (member, see, change, same-as, in, owned_by, keeps, or a number >= 100)" % (k,))
    names = link_names()
    for num, name in names.items():
        if name == k and str(num).isdecimal() and 100 <= int(num) <= 32767: return int(num)
    same = {int(num) for num, name in names.items() if isinstance(name, str) and name.lower() == k.lower()
            and str(num).isdecimal() and 100 <= int(num) <= 32767}   # a declared name in another case ("About" for about): only when one
    if len(same) == 1: return same.pop()                              # number answers it; a core kind's name stays exact
    raise S.Fail(400, "unknown link kind %r: member, see, change, same-as, in, owned_by, keeps, a number >= 100, or a declared link name (%s)"
                 % (k, ", ".join(sorted(map(str, names.values()))) or "none named"))


def whoami(me, a):
    """operator: the caller holds the operator's role (a member of operator:group); admin: it holds the role's rights in this request
    (the install root, or a member whose sign-in stepped up: core_is_operator under this request's core.elevated, step 72)"""
    w = S.whoami(me)
    b = _body((w.get("node") or {}).get("body") if isinstance(w.get("node"), dict) else None)
    with S.tx(me) as c: role, admin = c.execute("SELECT core_operator_member(%s::uuid), core_is_operator(%s::uuid)", (me, me)).fetchone()
    return {"host": S.PANEL_ORIGIN, "brain": "core", "revision": os.environ.get("BRAIN_BUILD") or None, "person": me, "user": me,
            "name": b.get("name"), "email": b.get("email"), "operator": role is True, "agent": S.AGENT.v,
            "groups": w.get("groups"), "admin": admin is True}


def search(me, a):
    lim = a.get("limit") or 20
    if not 1 <= lim <= 100: raise S.Fail(400, "limit is 1..100")
    hits = S.reads.find(me, dict({"q": [a["q"]], "lim": [str(lim)]}, **({"kind": [a["type"]]} if a.get("type") else {})))["results"]
    ids = [h["id"] for h in hits]; owner = {h["id"]: h.get("owned_by") for h in hits}
    with S.tx(me) as c:
        rows = {str(i): b for i, b in c.execute("SELECT id, body FROM node WHERE id = ANY(%s::uuid[]) AND core_may_see(id)", (ids,)).fetchall()}
    out = []
    for i in ids:
        if i not in rows: continue
        v = view({"id": i, "body": rows[i]})
        if a.get("type") and v["type"] != a["type"]: continue
        if not a.get("all") and (v["fields"].get("state") in ("Dropped", "Superseded") or v["fields"].get("status") in ("dropped", "superseded")): continue
        t = v["body"] or ""
        p = t.lower().find(a["q"].split()[0].lower()) if a["q"].split() else -1
        out.append({"id": i, "type": v["type"], "key": v["key"], "name": v["name"], "snippet": t[max(0, p - 60):p + 140] if p >= 0 else t[:200],
                    "owned_by": owner.get(i)})
        if len(out) >= lim: break
    return {"q": a["q"], "results": out}


def obj(me, a):
    nid = resolve(me, a["id_or_key"])
    lim = a.get("limit") or 50
    want = a.get("fields") or []
    inc = [p for p in ("facts", "links", "grants") if not want or p in want] + ["body", "meter", "filed_in"]
    n = S.get_node(me, nid, {"facts_limit": [str(max(1, min(200, lim)))], "include": inc, "max_bytes": [str(S.limit("tool_get_bytes"))]})
    v = view(n)
    for k in ("facts", "links", "grants", "can_change", "by", "at", "meter", "filed_in", "vouched", "facts_next", "links_next", "grants_next",
              "grants_hidden", "fields_bytes", "left_out"):
        if k in n: v[k] = n[k]
    if want: v = {k: x for k, x in v.items() if k in want or k.rsplit("_", 1)[0] in want or k in ("id", "revision", "left_out")
                  or ("object" in want and k not in ("facts", "links", "grants"))}
    return v


def fact(me, a):
    b = _body(a["body"]); b = dict(b, kind=a["kind"])
    if a.get("at"): b["at"] = a["at"]
    return S.write(me, [{"op": "fact", "node": resolve(me, a["about"]), "body": b, "source": a["source_uri"]}])[0]


def link(me, a):
    src, dst, k = resolve(me, a["from_"]), resolve(me, a["to"]), link_kind(me, a["kind"])
    ops = [{"op": "link", "src": src, "dst": dst, "kind": k}]
    if a.get("evidence") or a.get("why") or a.get("props"):
        ops.append({"op": "fact", "node": src, "body": {"kind": "link_source", "to": dst, "link_kind": k, "evidence": a.get("evidence"),
                                                        "why": a.get("why"), "props": a.get("props")}, "source": a.get("evidence") or "mcp:brain_link"})
    r = S.write(me, ops)
    return {"link": r[0], "fact": r[1] if len(r) > 1 else None}


def _doc(me, key):
    """the caller's own document at key, else the operator's, else None (a new one is the caller's own)"""
    c = S.key_find(me, key)
    return S.get_node(me, c, {"facts_limit": ["1"], "links_limit": ["1"]}) if c else None


def doc_upsert(me, a):
    n = _doc(me, a["key"])
    if n is None:
        if a.get("base_revision") not in (None, 0): raise S.Fail(409, "stale_revision: no document at this key yet", revision=0)
        b = {"kind": "Document", "name": a["title"], "doc_kind": a["kind"], "key": a["key"]}
        b.update({k: v for k, v in (a.get("fields") or {}).items() if v is not None})
        if a.get("body") is not None: b["text"] = a["body"]
        r = S.write(me, [{"op": "node", "key": a["key"], "body": b}])[0]
        return {"id": r.get("id"), "key": a["key"], "revision": r.get("rev"), "created": not r.get("existing")}
    if a.get("base_revision") is None or a["base_revision"] != n["rev"]:
        r = S.resent(me)                         # this call's write already committed: its kept answer, not a refusal
        if r: return {"id": str(n["id"]), "key": a["key"], "revision": r[0].get("rev"), "replayed": True}
    if a.get("base_revision") is None: raise S.Fail(409, "base_revision_required: read the document first, or use brain_document_edit", revision=n["rev"])
    if a["base_revision"] != n["rev"]: raise S.Fail(409, "stale_revision", revision=n["rev"])
    b = _body(n["body"]); b.update({"name": a["title"], "doc_kind": a["kind"]})
    for k, v in (a.get("fields") or {}).items():
        if v is None: b.pop(k, None)
        else: b[k] = v
    if a.get("body") is not None: b["text"] = a["body"]
    r = S.write(me, [{"op": "edit", "id": str(n["id"]), "rev": n["rev"], "body": b}])[0]
    return {"id": str(n["id"]), "key": a["key"], "revision": r.get("rev")}


def _edit_text(t, e, i):
    if not isinstance(e, dict): raise S.Fail(400, "edit %d is not an object" % i)
    if "old" in e:
        if not isinstance(e["old"], str) or not isinstance(e.get("new"), str) or not e["old"]: raise S.Fail(400, "edit %d: old and new are text" % i)
        c = t.count(e["old"])
        if c != 1: raise S.Fail(409, "edit %d: old occurs %d times (exactly once is needed)" % (i, c))
        return t.replace(e["old"], e["new"], 1)
    if "lines" in e:
        ln = e["lines"]; L = t.split("\n")
        if not (isinstance(ln, list) and len(ln) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in ln)) or not isinstance(e.get("text"), str):
            raise S.Fail(400, "edit %d: lines [a, b] and text" % i)
        x, y = ln
        if not (1 <= x <= len(L) + 1 and x - 1 <= y <= len(L)): raise S.Fail(400, "edit %d: lines out of range (1..%d)" % (i, len(L)))
        return "\n".join(L[:x - 1] + e["text"].split("\n") + L[y:])
    raise S.Fail(400, "edit %d: {old, new} or {lines, text}" % i)


def doc_edit(me, a):
    n = _doc(me, a["key"])
    if n is None: raise S.Fail(404, "not found: no document you may see at this key", key=a["key"])
    if a["base_revision"] != n["rev"]:
        r = S.resent(me)
        if r: return {"key": a["key"], "revision": r[0].get("rev"), "replayed": True}
        raise S.Fail(409, "stale_revision", revision=n["rev"], reason="stale_revision")
    b = _body(n["body"]); t = b.get("text") or ""; before = len(t.encode())
    for i, e in enumerate(a["edits"]): t = _edit_text(t, e, i)
    b["text"] = t
    r = S.write(me, [{"op": "edit", "id": str(n["id"]), "rev": n["rev"], "body": b}])[0]
    return {"key": a["key"], "revision": r.get("rev"), "bytes_changed": abs(len(t.encode()) - before)}


def card(me, a):
    about, waits = a.get("about") or [], a.get("waits_on") or []
    if not about and not waits: raise S.Fail(400, "a card is about something or waits on a card: give about or waits_on")
    b = {"kind": "Card", "name": a["title"], "state": "To do", "owner": a["owner"]}
    for k in ("due", "next", "impact", "number", "check", "holder", "act", "closes_on"):
        if a.get(k) is not None: b[k] = a[k]
    if a.get("kind"): b["card_kind"] = a["kind"]
    ops = [{"op": "node", "body": b, "as": "$card"}]
    ops += [{"op": "link", "src": "$card", "dst": resolve(me, x), "kind": link_kind(me, "about")} for x in about]
    ops += [{"op": "link", "src": "$card", "dst": resolve(me, x), "kind": link_kind(me, "waits_on")} for x in waits]
    ops += [{"op": "link", "src": "$card", "dst": resolve(me, x), "kind": link_kind(me, "supersedes")} for x in (a.get("supersedes") or [])]
    r = S.write(me, ops)
    return {"id": r[0].get("id"), "revision": r[0].get("rev"), "state": "To do", "links": len(r) - 1}


STR, INT, OBJ = {"type": "string"}, {"type": "integer"}, {"type": "object"}
ARR = {"type": "array", "items": {"type": "string"}}
TOOLS = {
    "brain_whoami": ("Which brain this chat reads and writes, and as whom: host, revision (the running build), person, name, email, "
                     "groups, whether you are the operator, and the agent claim of this connection.", {}, [], whoami),
    "brain_search": ("Find objects by words in their body: id, type, key, name, a snippet and owned_by (the id of the Type that owns "
                     "its type, core, or null: stale), newest first. type narrows to one type "
                     "(a body kind); dropped and superseded objects only with all=true.",
                     {"q": STR, "type": STR, "limit": INT, "all": {"type": "boolean"}}, ["q"], search),
    "brain_object": ("One object in full: type, key, name, revision, fields, body text, its newest facts (limit, default 50) and links. "
                     "id_or_key: a node id, or a key (yours, your groups', else the operator's). fields: the parts to return (object, facts, links, grants). "
                     "The answer stays within tool_get_bytes: what does not fit is named in left_out (a body too large comes as "
                     "fields_bytes; get_node reads it by field, with body_from).",
                     {"id_or_key": STR, "fields": ARR, "limit": INT}, ["id_or_key"], obj),
    "brain_fact": ("Record an observation about an object (about: id or key): kind, body (a JSON object as text, or plain text), "
                   "source_uri (where it was observed), at (when).", {"about": STR, "kind": STR, "body": STR, "source_uri": STR, "at": STR},
                   ["about", "kind", "body", "source_uri"], fact),
    "brain_link": ("Relate two objects (id or key each) with a link kind: member, see, change, same-as, in, owned_by, keeps, a number >= 100, or a "
                   "declared link name. evidence (a fact id or source URI), why and props are kept as a link_source fact on from_.",
                   {"from_": STR, "to": STR, "kind": STR, "evidence": STR, "why": STR, "props": OBJ}, ["from_", "to", "kind"], link),
    "brain_document_upsert": ("Create or update a Document by its stable key: title, kind (doc_kind), body (the full text), fields "
                              "(merged; a null removes one). base_revision: the revision you read (0 or absent for a new one); a moved "
                              "document is refused 409 stale_revision.",
                              {"key": STR, "kind": STR, "title": STR, "body": STR, "fields": OBJ, "base_revision": INT}, ["key", "kind", "title"], doc_upsert),
    "brain_document_edit": ("Change part of a Document's text: base_revision (required) and edits in order: {old, new} replaces the one "
                            "place old occurs; {lines: [a, b], text} replaces lines a..b (1-based; b = a - 1 inserts before a).",
                            {"key": STR, "base_revision": INT, "edits": {"type": "array", "items": OBJ}}, ["key", "base_revision", "edits"], doc_edit),
    "brain_card": ("Make a Card (state To do): title, owner, about (objects it is about) and/or waits_on (cards it waits on), due, next, "
                   "impact, supersedes; kind blocker with number, check, holder, act.",
                   {"title": STR, "owner": STR, "about": ARR, "waits_on": ARR, "supersedes": ARR, "due": STR, "next": STR, "impact": {"type": "number"},
                    "kind": STR, "number": INT, "check": STR, "holder": STR, "act": STR, "closes_on": STR}, ["title", "owner"], card),
}
READERS = ("brain_whoami", "brain_search", "brain_object")
WRITERS = tuple(n for n in TOOLS if n not in READERS)   # every other brain tool writes: listed with request_id and dry_run (C3a)
