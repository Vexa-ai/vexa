"""What can be done. The same list for people, Tools and Automations.

Each function does one thing in the open write it is given. Whether the caller may do it, the database decides at every line; here only
the form is looked at. A name such as `$task` was already made the id it stands for (write.py)."""

import inspect
import json

from core.api.language import links
from core.api.language.check_value import DEEPEST, is_too_deep
from core.api.nodes import asked, link_kinds, settings
from core.api.nodes.form import not_there
from core.api.nodes.own_collection import own_of
from core.api.nodes.patch import patched
from core.api.nodes.wrong import refuse_wrong
from core.api.request.refusal import REASON, Refusal, no_right

ONLY_SEEN = REASON["VX004"]          # as the database says it


class There(Exception):
    """There is a Node at this name already, so nothing of this write is done. answer: which one."""

    def __init__(self, answer):
        super().__init__()
        self.answer = answer


def make(base, body, key=None, within=None, back=False, *, filed_in=()):
    """* Makes a Node. If one is there under this name, it is left as it is; with `back`, one that has ended comes back. filed_in: the Collections the same write puts it into,
    as write.py finds them: it stands in their Group."""
    body, text = _read_and_kept(body)
    key = None if key is None else asked.text(key, "key")
    within = None if within is None else asked.id_of(within, "in")
    back = asked.yes_or_no(back, "back")
    _refuse_too_big(text)
    beside = _group_of(base, [asked.id_of(one, "dst") for one in filed_in])
    refuse_wrong(base, body, within=within or beside)
    [(id, rev, created)] = base.execute("SELECT id, rev, created FROM core_make_at(key => %s, body => %s, within => %s, beside => %s)", (key, text, within, beside))
    if created:
        return {"id": id, "rev": rev}
    if back:
        base.execute("SELECT core_bring_back(%s, 'person')", (id,))
    answer = {"id": id, "rev": rev, "already": True}
    if back:
        return answer
    raise There(answer)


def edit(base, id, rev, change=None, inside_only=None):
    """* Changes its text: the whole of it, some fields, or some words in it. Refused if somebody changed it meanwhile, or if it does not fit its Kind. inside_only: puts on
    the mark that it goes out by no Site, nor what lies in it, or takes it off. not_reached: how many Nodes in it that is not theirs to say of."""
    id, rev = asked.id_of(id), asked.whole(rev, "rev", 1, 2**31 - 2)
    if rev is None:
        raise asked.refuse("rev is the version that was read")
    if change is None and inside_only is None:
        raise asked.refuse("an edit has a change, or inside_only")
    if change is not None and (not isinstance(change, dict) or ("body" in change) == bool({"fields", "without", "places"} & set(change))):
        raise asked.refuse("a change is the whole body, or fields, without and places")
    asked.only(change or {}, ("body", "fields", "without", "places"), "change")
    before = base.execute("SELECT rev, body, inside_only FROM core_read_nodes(ARRAY[%s]::uuid[], '{\"body\": true}')", (id,))
    if not before:
        raise not_there(base, id)
    if before[0].rev != rev:
        raise Refusal(409, "changed", "Somebody changed it meanwhile. Read it again.", id=id, rev=before[0].rev)
    stays = before[0].inside_only if inside_only is None else asked.yes_or_no(inside_only, "inside_only")
    text = before[0].body
    if change is not None:
        body, text = _read_and_kept(change["body"] if "body" in change else patched(text, change))
    if (text, stays) == (before[0].body, before[0].inside_only):
        return {"id": id, "rev": rev, "already": True}
    if text != before[0].body:
        _refuse_too_big(text)
        refuse_wrong(base, body, node=id)
    # the database compares the version once more, so nothing is lost if somebody was quicker by a moment
    if not base.execute("UPDATE node SET body = %s, inside_only = %s, rev = %s WHERE id = %s RETURNING rev", (text, stays, rev + 1, id)):
        raise no_right(base, id, 403, *ONLY_SEEN)
    [(misses,)] = base.execute("SELECT core_mark_misses(%s)", (id,)) if inside_only else [(0,)]
    return {"id": id, "rev": rev + 1, **({"not_reached": misses} if misses else {})}


def link(base, src, dst, kind, until=None):
    """* Links two Nodes. A Right, a limit, lying in a Group and lying in a Collection are links too, and the same rules decide. kind: its number, which write.py made from the
    name. until: the last moment of a Right."""
    src, dst, until = asked.id_of(src, "src"), asked.id_of(dst, "dst"), asked.time_of(until)
    if until is not None and kind not in link_kinds.RIGHTS:
        raise asked.refuse("only a Right has an end")
    if kind == link_kinds.IN:
        dst = own_of(base, dst, make=True)
    answer = {"src": src, "dst": dst, "kind": link_kinds.names().get(kind, str(kind))}
    given = {**answer, "until": until} if until else answer
    # the guard of the database is asked before it is seen that the link is there, so "already" is said only to who might have made it
    if base.execute("INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, %s) ON CONFLICT (src, kind, dst) DO NOTHING RETURNING kind", (src, dst, kind, until)):
        return given
    if kind in link_kinds.RIGHTS:
        # it is given for longer now. A Right is never made shorter by giving it again: for that it is taken back
        if base.execute("UPDATE link SET until = %s::timestamptz WHERE src = %s AND dst = %s AND kind = %s"
                        " AND until < coalesce(%s::timestamptz, 'infinity') RETURNING kind", (until, src, dst, kind, until)):
            return given
        # the end that holds, and not the one that was asked
        [(holds,)] = base.execute("SELECT until FROM link WHERE src = %s AND dst = %s AND kind = %s", (src, dst, kind)) or [(None,)]
        answer = {**answer, "until": holds.isoformat()} if holds else answer
    return {**answer, "already": True}


def unlink(base, src, dst, kind):
    """* Ends a link."""
    src, dst = asked.id_of(src, "src"), asked.id_of(dst, "dst")
    if kind == link_kinds.IN:
        dst = own_of(base, dst) or dst
    [(ended,)] = base.execute("SELECT core_end_link(%s, %s, %s)", (src, dst, kind))
    if not ended:
        raise Refusal(404, "not_found", "There is no such link, or it is not yours to end.")
    return {"src": src, "dst": dst, "kind": link_kinds.names().get(kind, str(kind))}


def add_fact(base, node, body, source):
    """* Writes down that something happened."""
    node, source = asked.id_of(node, "node"), asked.text(source, "source")
    if not isinstance(body, dict):
        raise asked.refuse("the body of a Fact is an object")
    _refuse_too_deep(body)
    # Who may is asked by the guard of the table alone: the Broker adds what a service sent where it may change nothing. A stranger hears "not there"
    # from it.
    [(id,)] = base.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", (node, body, source))
    return {"id": id, "node": node}


def add_name(base, node, key, within=None):
    """* A second name for a Node."""
    node, key, within = asked.id_of(node, "node"), asked.text(key, "key"), None if within is None else asked.id_of(within, "in")
    base.execute("SELECT core_add_name(node => %s, key => %s, within => %s)", (node, key, within))
    return {"node": node, "key": key}


def end(base, id, why="person"):
    """* Ends a Node, and all that belongs to it alone and that they may end. It can come back. stayed: how many of those they may not end."""
    id = asked.id_of(id)
    [(fact,)] = base.execute("SELECT core_end_node(%s, %s)", (id, asked.text(why, "why", 32)))
    [(stayed,)] = base.execute("SELECT core_stayed(%s)", (id,))
    return {"id": id, **({} if fact else {"already": True}), **({"stayed": stayed} if stayed else {})}


def bring_back(base, id, why="person"):
    """* Brings back a Node that had ended. stayed: how many Groups, in it or belonging to it, did not come with it, for nobody keeps them any more."""
    id = asked.id_of(id)
    [(fact,)] = base.execute("SELECT core_bring_back(%s, %s)", (id, asked.text(why, "why", 32)))
    [(stayed,)] = base.execute("SELECT core_stayed(%s)", (id,)) if fact else [(0,)]
    return {"id": id, **({} if fact else {"already": True}), **({"stayed": stayed} if stayed else {})}


def invite(base, group, who, until=None, gives="see"):
    """* Asks somebody into a Group with this Right, see, change or keep, or asks to be let in with it. The answer is the same whether the address is known here or not."""
    group, who = asked.id_of(group, "group"), asked.text(who, "who", 320)
    if gives not in links.RIGHTS:
        raise asked.refuse("gives is %s" % " or ".join(links.RIGHTS))
    [(until,)] = base.execute("SELECT core_invite(%s, %s, %s, %s)", (group, who, asked.time_of(until), gives))
    return {"group": group, "until": until.isoformat()}


def leave(base, group):
    """* Gives up what I was given in a Group. Its last Keeper names another one first."""
    group = asked.id_of(group, "group")
    base.execute("SELECT core_leave(%s)", (group,))
    return {"group": group}


def close(base, group, closed=True):
    """* Closes a Group, or with `closed` false opens it: then whoever has a Right in the one around it has it here too."""
    group, closed = asked.id_of(group, "group"), asked.yes_or_no(closed, "closed")
    base.execute("SELECT core_close_group(%s, %s)", (group, closed))
    return {"group": group, "closed": closed}


def accept(base, node):
    """* Yes to a Group somebody asked me into; and its Keeper brings in whoever was asked and has said yes. Whoever opens the address they were sent says it by that."""
    node = asked.id_of(node, "node")
    [(came,)] = base.execute("SELECT core_accept(%s)", (node,))
    return {"node": node, **({} if came else {"already": True})}


def decline(base, node):
    """* No to it, or it is given back. Whoever asked hears nothing of it."""
    node = asked.id_of(node, "node")
    base.execute("SELECT core_decline(%s)", (node,))
    return {"node": node}


def _group_of(base, collections):
    """The Group these Collections stand in; None when there are none."""
    if not collections:
        return None
    [(group,)] = base.execute("SELECT core_group_of_collections(%s::uuid[])", ([own_of(base, one, make=True) for one in collections],))
    return group


def _read_and_kept(body):
    """-> (the object, the text that is kept of it). It came as an object, or already as the text of one, which is kept letter by letter."""
    said = body
    if isinstance(body, str):
        try: said = json.loads(body)
        except (ValueError, RecursionError): said = None
    if not isinstance(said, dict):
        raise asked.refuse("body is a JSON object")
    _refuse_too_deep(said)
    return said, body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def _refuse_too_deep(body):
    """One that is kept could never be put into an answer again, and would break every list it stands in."""
    if is_too_deep(body):
        raise asked.refuse("body has at most %d things inside each other" % DEEPEST)


def _refuse_too_big(text):
    """No text is longer than the Setting. One that holds the bytes of a file may have as many as a file may, a third more in base64."""
    known = settings.values()
    most = known["body_bytes"]
    if '"encoding":"base64"' in text:
        most = max(most, known["file_bytes"] * 4 // 3 + 65536)
    if len(text.encode()) > most:
        raise Refusal(413, "too_big", "The text of a Node has at most %d bytes." % most, most=most)


OPERATIONS = {do.__name__: do for do in (make, edit, link, unlink, add_fact, add_name, end, bring_back, invite, leave, close, accept, decline)}
TAKES = {name: {field.name: field.default is field.empty for field in inspect.signature(do).parameters.values()
                if field.name != "base" and field.kind is not field.KEYWORD_ONLY}
         for name, do in OPERATIONS.items()}        # what a request may say to each, and whether it must
