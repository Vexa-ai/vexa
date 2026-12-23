"""declared_call.py · a declared tool's call: the offer it declares, what a call leaves open or leased in its session, and the refusals of its write steps (R2). M is the parent, and every global of it is read as M.NAME at call time, because the offline checks reassign them."""
import uuid
import mcp as M


def declared_offer(name, tool, session):
    offer = M.toolsession.offer_of(tool)
    if offer is None:
        raise M.S.Fail(404, "no such tool %r for this caller" % name)
    if offer.opens and session is None:
        raise M.S.Fail(400, "%s opens a node: it needs a session (initialize first)" % name)
    if offer.lease and session is None:
        raise M.S.Fail(400, "%s sets or clears a lease: it needs a session (initialize first)" % name)
    return offer


def after_declared(me, session, offer, answer):
    first = answer["results"][0] if answer["results"] else None
    if offer.lease and not M.S.AGENT.dry:
        if offer.lease == "take" and isinstance(first, dict) and first.get("id") and isinstance(first.get("rev"), int):
            M.toolsession.lease_in_session(me, session, first["id"], first["rev"])
            answer["lease"] = {"job": str(first["id"]), "rev": first["rev"]}
        elif offer.lease == "end":
            M.toolsession.lease_in_session(me, session, None, None)
    if offer.opens and not M.S.AGENT.dry:
        now_open = first.get("id") if isinstance(first, dict) else None
        if now_open and offer.opens_field():                # opens: "<field>": the node that field of the first answer names
            now_open = M.toolsession.field_of(me, now_open, offer.opens_field())
            if now_open and not M.S.may_see(me, now_open):   # a record the caller may not see is not open: nothing opens
                now_open = None
        if now_open:
            M.toolsession.open_in_session(me, session, now_open)
            M.session_changed(session)
        answer["now_open"] = now_open
    return answer


def step_refusal(i, a, op, prefix):
    """the first refusal of one step's op, kind, key or existing, else None"""
    if op in ("sign", "erase"): return "step %d: %s" % (i, op)
    if op in ("link", "unlink"):
        try: kn = M.S.kind_named(a.get("kind"))
        except M.S.Fail: return "step %d: an unknown link kind" % i
        a["kind"] = kn                                           # resolved once: the write runs the number checked here
        if kn in M.NO_TOOL_KINDS: return "step %d: a %s link" % (i, M.S.KIND_NAMES.get(kn, kn))
    if op == "fact" and a.get("source") == "consent": return "step %d: a consent fact" % i
    if op == "node" and a.get("key") is not None and not (isinstance(a["key"], str) and a["key"].startswith(prefix)):
        return "step %d: a key outside the tool's own prefix %s" % (i, prefix)   # S8: no seed keys, slots or free keys
    if "existing" in a and not (op == "node" and a["existing"] == M.toolsession.EXISTING and a.get("key") is not None
                                and a.get("space") is None):
        return "step %d: existing is \"unend\", on a keyed create in the caller's own space" % i
    return None


def step_ids(me, i, a, op, made, sent, own, owned, vouched, bad, ids):
    """the id fields of one step: refusals go to bad, the fixed ids to check go to ids"""
    for f in ("id", "node", "src", "dst"): step_id(me, i, a, op, f, made, sent, own, owned, vouched, bad, ids)


def step_id(me, i, a, op, f, made, sent, own, owned, vouched, bad, ids):
    v = a.get(f)
    if v is None: return
    if not isinstance(v, str): bad.append("step %d: %s is not a string id" % (i, f)); return
    if v in made: return
    if v in owned and v not in sent:                         # only ending, unending or editing the caller's own tool-keyed node
        if not (f == "id" and op in M.toolsession.OWN_TARGETS):
            bad.append("step %d: $own only as the id of an end, unend or edit" % i)
        return
    if v in own and v not in sent:                           # only filing a node made in this call, by an in link
        if not (op == "link" and f == "dst" and a.get("kind") == M.S.kind_named("in") and a.get("src") in made):
            bad.append("step %d: $account only as the dst of an in link from a node made in this call" % i)
        return
    if op == "node" and f == "id": bad.append("step %d: names an id" % i); return
    try: v = str(uuid.UUID(v))
    except ValueError: return                                # a ref name the core resolves (or refuses)
    if v == me:
        # the one exception: a link TO or FROM the caller's own identity node whose kind passes no access (a number >= 100,
        # resolved by step_refusal; member, see, change, same-as, in, owned_by, keeps and landing stay refused). An edit, fact,
        # end, create or unlink on it stays refused. Not counted among the fixed ids the vouch check reads: it is the caller's own.
        if op == "link" and f in ("src", "dst") and type(a.get("kind")) is int and a["kind"] >= 100 and a["kind"] not in M.NO_TOOL_KINDS:
            if v not in sent and not vouched: bad.append("step %d: a fixed id %s the caller did not send" % (i, v))
            return
        bad.append("step %d: the caller's own identity node" % i); return
    if v not in sent and not vouched: bad.append("step %d: a fixed id %s the caller did not send" % (i, v)); return
    ids.append((i, v))
