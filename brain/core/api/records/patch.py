"""An edit that changes only named paths of a stored body and writes it back in its own byte style (set, unset, old/new,
lines, is), and the read of the body at the revision the edit names."""

import json

from core.api.request import errors


# The byte styles a stored body may be in: the stored text is re-serialised in each until one gives back its bytes exactly; none ->
# refused, never re-formatted.
MERGE_STYLES = (
    (dict(ensure_ascii=True, separators=(",", ":")), ""), (dict(ensure_ascii=True), ""),
    (dict(ensure_ascii=False, separators=(",", ":")), ""), (dict(ensure_ascii=False), ""),
    (dict(ensure_ascii=True, indent=1), "\n"), (dict(ensure_ascii=False, indent=1), "\n"),
    (dict(ensure_ascii=True, indent=1), ""), (dict(ensure_ascii=False, indent=1), ""),
    (dict(ensure_ascii=False, indent=2), "\n"),
)
MERGE_FIELDS_MAX = 200


def _no_constant(x): raise ValueError("NaN or Infinity")


def patched(c, nid, a):
    """the new body text of a patch edit: the stored body with only the named paths changed, written back in its own byte style.
    patch: entries applied in order, {path, set}, {path, unset: true}, {path, old, new} (old occurs exactly once in the text at path),
    {path, is} (writes nothing: refused unless the value at path equals is exactly, any JSON type, so a tool's expect guards the
    whole field and not a substring of it) or {path, lines: [a, b], text} (lines a..b of the text at path, counted as
    brain_document_edit counts them); path is a non-empty list of keys and indexes, a key first, never kind. set {field: value} and
    unset [field] are entries at a top-level path, with their own refusals. Refused: a stale revision (409, before anything else is
    told), a stored body that is not a JSON object in a known style (409), a text entry that does not match (409), a path that is not in
    the body (409), a patch with no effect."""
    st, un = a.get("set"), a.get("unset")
    if st is not None and not isinstance(st, dict): raise errors.Fail(400, "set is an object {field: value}")
    if un is not None and not (isinstance(un, list) and all(isinstance(k, str) for k in un)): raise errors.Fail(400, "unset is a list of field names")
    st, un = st or {}, un or []
    names = list(st) + un
    if len(set(names)) != len(names): raise errors.Fail(400, "a field is named twice in set and unset")
    if any(not k or "\x00" in k for k in names): raise errors.Fail(400, "a field name is non-empty text with no NUL character")
    for v in st.values():
        try: json.dumps(v, allow_nan=False)
        except ValueError as exc: raise errors.Fail(400, "set holds NaN or Infinity, which is not JSON") from exc
    es = list(a.get("patch") or []) if isinstance(a.get("patch", []), list) else None
    if es is None: raise errors.Fail(400, "patch is a list of entries")
    es += [{"path": [k], "set": v} for k, v in st.items()] + [{"path": [k], "unset": True} for k in un]
    if not es: raise errors.Fail(400, "an edit names at least one entry in patch, set or unset")
    if len(es) > MERGE_FIELDS_MAX: raise errors.Fail(400, "an edit names at most %d entries" % MERGE_FIELDS_MAX)
    for e in es: entry_ok(e)
    tops = {e["path"][0] for e in es}
    if "kind" in tops: raise errors.Fail(400, "kind cannot be patched: a node's kind stays what it is")
    raw = read_at(c, nid, a)[0]
    try: body = json.loads(raw, parse_constant=_no_constant)
    except ValueError as exc: raise errors.Fail(409, "the stored body is not strict JSON: a merge cannot apply; send the whole body", reason="merge_refused") from exc
    if not isinstance(body, dict): raise errors.Fail(409, "the stored body is not a JSON object: a merge cannot apply; send the whole body", reason="merge_refused")
    style = next((s for s in MERGE_STYLES if json.dumps(body, **s[0]) + s[1] == raw), None)
    if style is None: raise errors.Fail(409, "the stored body's bytes match no known serialisation, so a merge cannot keep the other fields "
                                      "byte-identical; send the whole body", reason="merge_refused")
    for k in un:
        if k not in body: raise errors.Fail(400, "unset names %r, a field the body does not have" % k)
    new = json.loads(raw)                                        # key order kept; a new field goes last
    for e in es: apply_entry(new, e)
    out = json.dumps(new, **style[0]) + style[1]
    if out == raw: raise errors.Fail(400, "every named path already holds that value; nothing to change")
    back = json.loads(out)                                       # the allow-list, checked on the result itself
    if any(k not in tops and (k not in back or json.dumps(back[k], **style[0]) != json.dumps(body[k], **style[0])) for k in body) \
            or any(k not in body and k not in tops for k in back) or back.get("kind") != body.get("kind"):
        raise errors.Fail(500, "patch: a field outside the named paths changed")
    return out


def read_at(c, nid, a):
    """(body text, rev) of the node an edit is on, at the revision the edit names: 404/403 when the caller may not change it, 409
    stale_revision when its revision is not a["rev"]. The UPDATE after it is refused by the database too if the revision moves
    (its node_edit check), so what an edit computes from this text (language/computed_fields.py resolved) is of the revision it writes over."""
    got = c.execute("SELECT body, rev, core_may_change(id) FROM node WHERE id = %s", (nid,)).fetchone()
    if not got or not got[2]: raise errors.Fail(0, "no row", id=nid)   # not visible: 404; visible but not the caller's to change: 403
    if a["rev"] != got[1]:
        raise errors.stale(a["rev"], got[1])
    return got[0], got[1]


def entry_ok(e):
    """the shape of one patch entry (400 before the body is read)"""
    p = e.get("path") if isinstance(e, dict) else None
    if not (isinstance(p, list) and p and isinstance(p[0], str)
            and all((isinstance(k, str) and k and "\x00" not in k) or (type(k) is int and k >= 0) for k in p)):
        raise errors.Fail(400, "a patch entry names path: a non-empty list of keys and indexes, a key first")
    if set(e) - {"path"} not in ({"set"}, {"unset"}, {"old", "new"}, {"lines", "text"}, {"is"}):
        raise errors.Fail(400, "a patch entry is {path, set}, {path, unset}, {path, old, new}, {path, lines, text} or {path, is}")
    for f in ("set", "is"):
        if f not in e: continue
        try: json.dumps(e[f], allow_nan=False)
        except ValueError as exc: raise errors.Fail(400, "%s: NaN and Infinity are not JSON" % f) from exc
    if "unset" in e and e["unset"] is not True: raise errors.Fail(400, "unset is true")
    if "old" in e and not (isinstance(e["old"], str) and e["old"] and isinstance(e["new"], str)): raise errors.Fail(400, "old and new are text, old not empty")
    if "lines" in e and not (isinstance(e["lines"], list) and len(e["lines"]) == 2 and all(type(x) is int for x in e["lines"])
                             and isinstance(e["text"], str)): raise errors.Fail(400, "lines [a, b] and text")


def apply_entry(body, e):
    """one patch entry on the parsed body, in place; 409 when the body lacks what the entry names"""
    p, box = e["path"], body
    for k in p[:-1]:
        if (isinstance(box, dict) and isinstance(k, str) and k in box) or (isinstance(box, list) and type(k) is int and k < len(box)): box = box[k]
        else: raise errors.Fail(409, "path %s is not in the body" % json.dumps(p), reason="path_missing")
    k = p[-1]
    there = (isinstance(box, dict) and isinstance(k, str) and k in box) or (isinstance(box, list) and type(k) is int and k < len(box))
    if "set" in e and (there or (isinstance(box, dict) and isinstance(k, str))): box[k] = e["set"]; return
    if not there: raise errors.Fail(409, "path %s is not in the body" % json.dumps(p), reason="path_missing")
    if "unset" in e: del box[k]; return
    if "is" in e:                                       # exact equality, JSON types kept apart (1, 1.0 and true differ), checks only
        if json.dumps(box[k], sort_keys=True) != json.dumps(e["is"], sort_keys=True):
            raise errors.Fail(409, "the value at %s is not the one expected" % json.dumps(p), reason="value_mismatch")
        return
    t = box[k]
    if not isinstance(t, str): raise errors.Fail(409, "the value at %s is not text" % json.dumps(p), reason="text_mismatch")
    if "old" in e:
        n = t.count(e["old"])
        if n != 1: raise errors.Fail(409, "old occurs %d times at %s (exactly once is needed)" % (n, json.dumps(p)), reason="text_mismatch", count=n)
        box[k] = t.replace(e["old"], e["new"], 1); return
    L, (x, y), u = t.split("\n"), e["lines"], t + "\n"
    if not (1 <= x <= len(L) + 1 and x - 1 <= y <= len(L)): raise errors.Fail(409, "lines out of range (1..%d) at %s" % (len(L), json.dumps(p)), reason="text_mismatch")
    head, tail = sum(len(s) + 1 for s in L[:x - 1]), sum(len(s) + 1 for s in L[:y])      # where line x starts; where line y + 1 starts
    box[k] = u[:head] + e["text"] + ("\n" + u[tail:-1] if y < len(L) else "")         # the other lines keep their bytes
