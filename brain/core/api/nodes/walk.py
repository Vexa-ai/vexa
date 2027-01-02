"""From one Node along one kind of link, to those it leads to, and on from there."""

from core.api.nodes import asked, link_kinds, settings
from core.api.nodes.form import decrypt_place, encrypt_place, must_see, node_from, read_for_answer, read_longer
from core.api.nodes.size import fit
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

WAYS_KEPT = 5000            # all of them stand in the place to go on from, and that goes to the caller and back


def walk(caller, node, kind, depth=1, way="out", fields=None, after=None, most=50, bytes=None):
    """* Up to five steps along this kind of link, and only through Nodes the caller sees. The near ones come first; `path` is the way to each."""
    node, depth, most = asked.id_of(node, "node"), asked.whole(depth, "depth", 1, 5, 1), settings.lines_of(most, 50)
    way, number, fields = asked.way_of(way), link_kinds.number_of(kind), asked.fields_of(fields)
    longest, look_at_most = settings.value_of("answer_bytes"), settings.value_of("links_look_most")
    longest = asked.whole(bytes, "bytes", 1, longest, longest)
    question = ["walk", node, number, depth, way]
    # what is still to do: the ways whose ends were not looked at yet, the first of them from this place on
    to_do = decrypt_place(caller, question, after) or {"ways": [[]], "place": None}
    with as_caller(caller) as base:
        must_see(base, node)
        ways, to_do = _go_on(base, node, number, way, depth, most, to_do, look_at_most)
        ends, pieces = list(dict.fromkeys(path[-1] for path in ways)), {"body": asked.body_wanted(fields)}
        lines, unread = read_for_answer(base, ends, pieces)
    if unread: lines, unread = read_longer(caller, ends, pieces, longest)
    nodes = [{"path": path, **node_from(caller, lines[path[-1]])} for path in ways if path[-1] in lines]
    following = encrypt_place(caller, question, to_do)
    return fit({"nodes": nodes, **({"next": following} if following else {}), **({"unread": unread} if unread else {})}, longest)


def _go_on(base, start, number, way, depth, most, to_do, look_at_most):
    """The next ways, at most so many, and what is left to do then; None when that was all. look_at_most: how much of the caller's own is gone through in one
    call. Then it stops with a place to go on from, so a page may be short. What others tied is not counted, so no short page tells of it."""
    ways, at, found, looked = to_do["ways"], to_do["place"], [], 0
    while ways and len(found) < most and looked < look_at_most:
        path = ways[0]
        lines = base.execute("SELECT id, ended, readable, looked, place FROM core_links_of(%s, %s::smallint, %s, %s::jsonb, %s)",
                             (path[-1] if path else start, number, way, asked.as_json(at), most - len(found)))
        # the last line says how it went on. There is none at all when the caller does not see this one any more: then it leads nowhere
        *lines, (_, _, _, seen, at) = lines or [(None, None, None, 0, None)]
        looked += max(seen or 0, 1)
        for end, ended, readable, _, _ in lines:
            # what the caller does not see, or what has ended, leads nowhere, and nobody goes in a circle
            if not readable or ended or end == start or end in path:
                continue
            found.append([*path, end])
            if len(path) + 1 < depth:
                ways.append([*path, end])
        if at is None:
            ways.pop(0)
        if len(ways) > WAYS_KEPT:
            raise Refusal(413, "too_big", "Too many ways lead on from here. Ask for fewer steps (depth), and then from the Nodes it leads to.")
    return found, {"ways": ways, "place": at} if ways else None
