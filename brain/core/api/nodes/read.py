"""Opening Nodes: one, several, one by its name, an earlier text; and was its text written by somebody the Brain trusts."""

import json

from core.api.nodes import asked, link_kinds, settings
from core.api.nodes.form import NOT_FOUND, decrypt_place, node_from, not_there, read_for_answer, read_lines, read_longer, refuse_not_there
from core.api.nodes.size import PIECES, fit
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

MOST = 1000                 # ids in one question. What does not fit into the answer is only named there, so more would be for nothing
# what may be asked of each piece that comes in pages
PAGES = {"facts": ("most", "after", "kinds"), "links": ("most", "after", "kind", "ended", "kinds", "fields"), "rights": ("most", "after")}


def get_node(caller, id, wants=None):
    """* Its text, what happened to it, its links, who has a Right on it. Only what was asked, and no longer than was asked."""
    given = get_nodes(caller, [id], wants)
    if not given["nodes"]:
        refuse_not_there(caller, id)
    return given["nodes"][0]


def get_node_by_name(caller, key, within=None, wants=None, or_none=None):
    """* By a name: in this Group, or mine first, then in my Groups, then in «all». `or_none`: that nobody has it yet is an answer too, and so it is None. One that the caller
    may not see is None as well."""
    key, or_none = asked.text(key, "key"), asked.yes_or_no(or_none, "or_none")
    within = None if within is None else asked.id_of(within, "in")
    try:
        with as_caller(caller) as base:
            [(id,)] = base.execute("SELECT core_find_name(key => %s, within => %s)", (key, within))
        if id is None: raise Refusal(404, "not_found", NOT_FOUND)
        return get_node(caller, id, wants)
    except Refusal as no:
        if or_none and no.why == "not_found": return None
        raise


def get_nodes(caller, ids, wants=None):
    """* Several at once, in the order asked. What is not there, or not for the caller, is `missing`; what did not fit is `unread`."""
    ids = asked.ids_of(ids)
    if len(ids) > MOST:
        raise Refusal(413, "too_big", "At most %d Nodes at once." % MOST, most=MOST)
    ask, questions, longest = _what_is_wanted(caller, ids, wants)
    link_kinds.names(fresh=True)                              # asked for now: inside the reading no second one may be opened
    with as_caller(caller) as base:
        lines, unread = read_for_answer(base, ids, ask)
    if unread: lines, unread = read_longer(caller, ids, ask, longest)
    nodes = [node_from(caller, lines[id], questions) for id in ids if id in lines]
    answer = {"nodes": nodes, "missing": [id for id in ids if id not in lines and id not in unread], "unread": unread}
    return fit(answer, longest)


def leads_to(caller, id, body, name):
    """* The Nodes this one leads to by this name: what stands in its field so called, else the other ends of its links of this kind. A Package may declare either.
    body: its text, which was read already. So whoever gives out a job and whoever reads for it never mean two things."""
    said = body.get(name)
    if said: return said if isinstance(said, list) else [said]
    found = get_node(caller, id, {"pieces": ["links"], "links": {"kind": name}})
    if found.get("next") or found.get("left_out"): raise Refusal(409, "refused", "This is tied to more than can be read: %s." % name)
    return [link["id"] for link in found["links"] if link["kind"] == name and link["way"] == "out"]


def get_text_at(caller, id, rev):
    """* An earlier text, with who wrote it and when, for whoever may recall it: an act of core/sql/access/rules.sql."""
    id, rev = asked.id_of(id), asked.whole(rev, "rev", 1, 2**31 - 1)
    if rev is None:
        raise asked.refuse("rev is the number of a version")
    with as_caller(caller) as base:
        for body, by, at in base.execute("SELECT body, by, at FROM core_text_at(%s, %s)", (id, rev)):
            if body is None:
                raise Refusal(410, "not_kept", "The text of this version is no longer kept.", id=id, rev=rev)
            return {"id": id, "rev": rev, "by": by, "at": at.isoformat(), "body": json.loads(body)}
        raise not_there(base, id)


def trusted(caller, node, group=None):
    """* Was the text there is now written by a Keeper of «all», or of this Group, and by no Automation. A look that fails is a refusal, and never a no.
    It says who wrote, and gives nothing: whoever reads a trusted text may do no more by it than the database lets them."""
    node, group = asked.id_of(node), None if group is None else asked.id_of(group, "group")
    with as_caller(caller) as base:
        line = read_lines(base, [node], {}).get(node)
        if line is None:
            raise not_there(base, node)
        by_theirs = group and base.execute('SELECT node FROM core_by_keeper(nodes => ARRAY[%s]::uuid[], "group" => %s)', (node, group))
    return line.by_keeper or bool(by_theirs)


def _what_is_wanted(caller, ids, wants):
    """`wants` of the page, checked: what the database is asked, the questions by which places are encrypted, and how long the answer may be."""
    wants = asked.only(wants or {}, ("pieces", "fields", "bytes", "facts", "links", "rights"), "wants")
    pieces = asked.words_of(wants.get("pieces"), "pieces") or list(PIECES)
    if not set(pieces) <= set(PIECES):
        raise asked.refuse("pieces are some of %s" % ", ".join(PIECES))
    fields, most = asked.fields_of(wants.get("fields")), settings.value_of("answer_bytes")
    ask, questions = {"body": asked.body_wanted(fields)} if "body" in pieces else {}, {}
    for piece in PAGES:
        if piece in pieces:
            ask[piece], questions[piece] = page_of(caller, ids, piece, wants.get(piece))
    return ask, questions, asked.whole(wants.get("bytes"), "bytes", 1, most, most)


def page_of(caller, ids, piece, page):
    """One piece as core_read_nodes takes it, and its question. A page goes on for one Node alone: each has a place of its own."""
    page = asked.only(page or {}, PAGES[piece], piece)
    ask = {"most": settings.lines_of(page.get("most"), 50 if piece == "facts" else 200)}
    if page.get("kinds") is not None:
        ask["kinds"] = asked.words_of(page["kinds"], "kinds")
    if page.get("kind") is not None:
        ask["kind"] = link_kinds.number_of(page["kind"])
    if asked.yes_or_no(page.get("ended"), "ended"):
        ask["ended"] = True
    if page.get("fields") is not None:
        ask["fields"] = asked.fields_of(page["fields"])
    question = [piece, {name: value for name, value in ask.items() if name != "most"}]
    if page.get("after") is not None:
        if len(ids) > 1:
            raise asked.refuse("after reads on in one Node, not in several")
        ask["after"] = decrypt_place(caller, [ids[0], question], page["after"])
    return ask, question
