"""The name each declared tool is called by, for one caller.

A plain name is everyone's: a tool of a package landed on everyone keeps it. A tool of a place (a group, or the caller alone) keeps its plain
name only while no other tool the caller is offered has that name, in any letter case. Otherwise it is offered under its full name,
<name>__<package>__<place>, which the core makes from the package's name and the place's id: the same for every version of that package at
that place. A plain name that no longer means one tool is refused, with the full names it could mean, and never guessed. So joining a group
never makes a plain name run another tool, and a member reaches both tools of one name.

Whose a place's tool is stands in its description and in every answer, in words the core writes; what the package says is quoted after them.
"""

import json
import re

from core.api.request import errors, transaction


PLACES = "SELECT setup, place, package, place_body FROM core_tool_places(%(s)s::uuid[])"


class Offered(dict):
    """name -> (tool, parent id, shared), as declared() gives it. refused: a name that means more than one tool -> the names to call instead;
    owners: a full name two tools would have -> whose each is, told apart by its place"""
    def __init__(self):
        super().__init__()
        self.refused, self.owners = {}, {}


def places(c, sids):
    """setup id -> (place id, package, place name) of the setup's first landing on the caller's side; None for a setup landed on everyone.
    The name of a place the caller may not see is not given. A setup with no landing there is left out (place_of)."""
    out = {}
    for sid, scope, package, body in c.execute(PLACES, {"s": sorted(sids)}).fetchall():
        sid, scope = str(sid), str(scope)
        if scope == transaction.ALL: out[sid] = None
        else: out.setdefault(sid, (scope, package, place_name(body)))
    return out


def place_of(places, tool, sid, by_operator):
    """the place of one offered tool: None for everyone's. A setup with no row of `landed` (landed by a link alone) is everyone's when the
    operator wrote it or the tool; any other is a place of its own, named by the setup."""
    if sid in places: return places[sid]
    return None if tool.get("vouched") or sid in by_operator else (sid, "setup", None)


def place_name(body):
    try: name = json.loads(body).get("name") if body else None
    except (ValueError, AttributeError): name = None
    return name if isinstance(name, str) else None


def full_name(name, place):
    scope, package, _ = place
    return "%s__%s__%s" % (name, re.sub(r"[^a-z0-9_-]", "_", package.lower()), scope.replace("-", "")[-12:])   # the id's random end


def whose(me, place):
    """the core's words on whose a place's tool is; None for everyone's"""
    if place is None: return None
    scope, package, name = place
    if package == "setup" and name is None: return "Of no package: a setup landed at a place you are in."
    if scope == str(me): return "Of the package %s, installed for you alone." % quote(package)
    return "Of the package %s at the group %s." % (quote(package), quote(name) if name else "that you are in")


def quote(x, n=80):
    t = "".join(ch for ch in str(x) if ch.isprintable()).replace("«", "").replace("»", "")
    return "«" + (t[:n] + "…" if len(t) > n else t) + "»"


def named(me, entries, places, by_operator=frozenset()):
    """entries: (name, tool, sid, shared) in the order of precedence; by_operator: the setups the operator wrote. Gives an Offered in the
    order of the entries. Everyone's tools are named first, by their plain names, the first of one name winning. A place's tool keeps its plain
    name only when it alone has that name in any letter case and the name holds no "__"; else it gets its full name, unless that is one of
    everyone's names in any letter case, or another tool's full name too: then it is given to neither. places None: no place is known, and
    every tool given is the operator's own (declared_tools.declared keeps only those), named as everyone's."""
    if places is None: places, by_operator = {}, {e[2] for e in entries}
    where = [place_of(places, e[1], e[2], by_operator) for e in entries]
    alike, everyone = {}, {}                                   # a plain name in lower case -> the tools that have it; everyone's name -> entry
    for i, (name, tool, _, _) in enumerate(entries):
        alike.setdefault(name.lower(), set()).add(tool["id"])
        if where[i] is None: everyone.setdefault(name, i)
    called = {i: name for name, i in everyone.items()}
    full = {}                                                  # a place's name -> its entries
    for i, (name, tool, _, _) in enumerate(entries):
        if where[i] is not None:
            full.setdefault(full_name(name, where[i]) if len(alike[name.lower()]) > 1 or "__" in name else name, []).append(i)
    taken = {n.lower() for n in everyone}
    out = Offered()
    for name, ids in full.items():
        if name.lower() in taken: continue                     # everyone's name is never given to a place's tool
        if len({entries[i][1]["id"] for i in ids}) > 1:
            out.refused[name] = [name]
            out.owners[name] = sorted("%s Place %s." % (whose(me, where[i]), where[i][0]) for i in ids)
            continue
        called.update((i, name) for i in ids)
    for i in sorted(called):
        name, (plain, tool, sid, shared) = called[i], entries[i]
        out.setdefault(name, (dict(tool, whose=whose(me, where[i])) if where[i] else tool, sid, shared))
        if name != plain and plain not in everyone:
            out.refused.setdefault(plain, []).append(name)
    for plain, names in out.refused.items():                   # with everyone's names that differ from it only in letter case
        names[:] = sorted(set(names) | {n for n in everyone if n.lower() == plain.lower()})
    return out


def not_offered(found, name):
    """the refusal of a name the caller is not offered: 409 with the full names when the name means more than one tool"""
    if isinstance(found, Offered) and name in found.refused:
        owners = found.owners.get(name)
        if owners:
            raise errors.Fail(409, "%r names more than one tool, and neither is called by it: %s" % (name, " ".join(owners)),
                              owners=owners, reason="ambiguous")
        raise errors.Fail(409, "%r names more than one tool: call one of %s" % (name, ", ".join(found.refused[name])),
                          names=found.refused[name], reason="ambiguous")
    raise errors.Fail(404, "no such tool %r for this caller" % name)


def told_whose(tool, answer):
    """a place's tool says whose it is in its answer; a key "whose" the answer has already is kept"""
    if tool.get("whose") and isinstance(answer, dict): answer.setdefault("whose", tool["whose"])
    return answer
