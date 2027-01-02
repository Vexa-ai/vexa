"""Finding Nodes, and people among them. Who may see what is no question here: the database gives only what the caller sees now."""

import re

from core.api.language.condition import check_condition
from core.api.nodes import asked, link_kinds, settings
from core.api.nodes.form import decrypt_place, encrypt_place, must_see, node_from, read_for_answer, read_longer
from core.api.nodes.own_collection import own_of
from core.api.nodes.read import get_nodes, page_of
from core.api.nodes.size import fit
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

ORDER = re.compile(r"-?(new|changed|record\.[A-Za-z_][A-Za-z0-9_]{0,63})")
FOUND = """SELECT id, place FROM core_find(kind => %s, words => %s, cond => %s::jsonb, within => %s, right_of => %s,
  sorted_by => %s, ended => %s, after => %s::jsonb, most => %s, linked => %s::jsonb)"""


def find(caller, kind=None, words=None, where=None, within=None, right_of=None, linked=None, order="new", ended=False, fields=None, after=None, most=50,
         links=None, count=False, bytes=None):
    """* Finds Nodes by all that is given: a Kind, words, a condition, a Collection, whose Right, what it is linked to. A page at a time.
    The newest or the greatest first; `-` in front of the order turns it round. links: a page of the links of each, as `wants.links` has it. count: how many there are in all."""
    kind = None if kind is None else asked.words_of([kind], "kind")[0]
    words = None if words is None else asked.text(words, "words", 1000)
    condition_of(where)
    if not isinstance(order, str) or not ORDER.fullmatch(order):
        raise asked.refuse("order is new, changed or record.<field>, with - in front for the other way round")
    within = None if within is None else asked.id_of(within, "in")
    right_of = caller.judged if right_of == "me" else None if right_of is None else asked.id_of(right_of, "right_of")
    linked = ways_of(linked)
    fields, most = asked.fields_of(fields), settings.lines_of(most, 50)
    ended = asked.yes_or_no(ended, "ended")
    if asked.yes_or_no(count, "count") and (ended or right_of):
        raise asked.refuse("count is not told together with ended or right_of")
    pieces, questions, total = {"body": asked.body_wanted(fields)}, {}, None
    if links is not None:
        if isinstance(links, dict) and "after" in links:
            raise asked.refuse("the links of one Node are read on by nodes, with its id")
        pieces["links"], questions["links"] = page_of(caller, [], "links", links)
        link_kinds.names(fresh=True)                          # asked for now: inside the reading no second one may be opened
    longest = settings.value_of("answer_bytes")
    longest = asked.whole(bytes, "bytes", 1, longest, longest)
    question = ["find", kind, words, where, within, right_of, order, ended, linked]
    after = decrypt_place(caller, question, after)
    with as_caller(caller) as base:
        if within is not None:
            within = own_or_itself(base, within)
            if within is None:                                # each Group has its own of this one, and mine is not made yet
                return {"nodes": [], **({"total": 0} if count else {})}
        *found, (_, following) = base.execute(FOUND, (kind, words, asked.as_json(where), within, right_of, order, ended, asked.as_json(after), most,
                                                     asked.as_json(linked)))
        ids = [id for id, _ in found]
        lines, unread = read_for_answer(base, ids, pieces)
        if count:
            [(counted,)] = base.execute("SELECT core_tally(%s::jsonb, NULL, NULL, NULL)", (asked.as_json({"kind": kind, "words": words, "where": where, "within": within, "linked": linked}),))
            total = None if counted["partial"] else counted["counted"]
    if unread: lines, unread = read_longer(caller, ids, pieces, longest)
    nodes = [node_from(caller, lines[id], questions) for id in ids if id in lines]
    following = encrypt_place(caller, question, following)
    return fit({"nodes": best_name_first(nodes, words), **({"next": following} if following else {}), **({} if total is None else {"total": total}),
                **({"unread": unread} if unread else {})}, longest)


def condition_of(where):
    """A condition that the database can judge, or a refusal with what is wrong in it."""
    wrong = [] if where is None else check_condition(where, search=True)
    if wrong:
        raise Refusal(400, "invalid", "where does not hold together.", wrong=wrong)


def ways_of(linked):
    """What the Nodes are linked to, as core_find takes it: [{to, steps: [{kind, way, upto, of_kind?}]} or {any: [such ways]}], each kind by its number. None: nothing is asked."""
    if linked is None:
        return None
    return [_way_or_any(one) for one in asked.list_of(linked, 3, "linked")]


def _way_or_any(said):
    """Of `any` one way is enough. It holds ways and nothing else, so there is none inside another."""
    if isinstance(said, dict) and "any" in said:
        return {"any": [_way(one) for one in asked.list_of(asked.only(said, ("any",), "any of linked")["any"], 3, "any")]}
    return _way(said)


def _way(said):
    asked.only(said, ("to", "steps"), "a way of linked")
    return {"to": [asked.id_of(id, "to") for id in asked.list_of(said.get("to"), 20, "to")], "steps": [step_of(one) for one in asked.list_of(said.get("steps"), 3, "steps")]}


def step_of(said, upto=True):
    """One link, or with `upto` the same one several times. Only the links of Packages: for a Collection there is `in`, for a Right `right_of`."""
    asked.only(said, ("kind", "way", "of_kind") + ("upto",) * upto, "a step")
    return {"kind": link_kinds.number_of_packages(said.get("kind")), "way": asked.way_of(said.get("way", "out")), "upto": asked.whole(said.get("upto"), "upto", 1, 5, 1),
            **({"of_kind": asked.words_of([said["of_kind"]], "of_kind")[0]} if said.get("of_kind") is not None else {})}


def own_or_itself(base, collection):
    """The Collection to look into: this one, or my Group's own of one that each Group has for itself. None: there is none yet."""
    must_see(base, collection)
    return own_of(base, collection)


def best_name_first(nodes, words):
    """Within this one page: the Node whose name is these words, then those whose name begins with them, then the rest as they came."""
    if not words:
        return nodes
    wanted = words.strip().casefold()

    def rank(node):
        body = node.get("body") or {}
        name = str(body.get("name") or body.get("title") or "").strip().casefold()
        return 0 if name == wanted else 1 if name.startswith(wanted) else 2
    return sorted(nodes, key=rank)


def people(caller, ids=None, group=None, after=None, most=100):
    """* The people I see, by name, picture and address; with `group`, those who were let into that one; or only these. Whoever I do not see, or is gone, is left out."""
    fields = ["name", "picture"]
    if ids is None: found = find(caller, kind="User", within=group, fields=fields, after=after, most=settings.lines_of(most, 100))
    elif group or after: raise asked.refuse("people are asked for by ids or by a Group, and not by both")
    else: found = get_nodes(caller, ids, {"pieces": ["body"], "fields": fields})
    if found.get("unread"): raise Refusal(413, "too_big", "These are too many for one answer. Ask for fewer at once.")
    seen = [one for one in found["nodes"] if one["kind"] == "User" and "ended" not in one]
    with as_caller(caller) as base: proved = {row.account: row.address for row in base.execute(ADDRESSES, ([one["id"] for one in seen],))} if seen else {}
    return {"people": [_face(one, proved.get(one["id"])) for one in seen], **({"next": found["next"]} if "next" in found else {})}


ADDRESSES = "SELECT account::text, address FROM core_addresses_of(%s::uuid[])"          # those they proved: no text of theirs says one


def _face(node, address):
    body = node.get("body") or {}
    said = {"name": body.get("name"), "picture": body.get("picture"), "address": address}
    return {"id": node["id"], **{field: str(value) for field, value in said.items() if value}}
