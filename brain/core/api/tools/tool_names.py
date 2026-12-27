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

from core.api.request import errors

EVERYONE = "00000000-0000-0000-0000-000000000001"

PLACES = "SELECT setup, place, package, place_body FROM core_tool_places(%(s)s::uuid[])"


class Offered(dict):
    """name -> (tool, parent id, shared), as declared() gives it; refused: a plain name that means more than one tool -> their full names"""
    def __init__(self):
        super().__init__()
        self.refused = {}


def places(c, sids):
    """setup id -> (place id, package, place name) of the setup's first landing on the caller's side; None for a setup landed on everyone.
    The name of a place the caller may not see is not given. A setup with no landing there is left out (place_of)."""
    out = {}
    for sid, scope, package, body in c.execute(PLACES, {"s": sorted(sids)}).fetchall():
        sid, scope = str(sid), str(scope)
        if scope == EVERYONE: out[sid] = None
        else: out.setdefault(sid, (scope, package, place_name(body)))
    return out


def place_of(places, tool, sid):
    """the place of one offered tool: None for everyone's. A setup landed with no package (no row of `landed`) is everyone's only when its
    tool is the operator's; any other is a place of its own, named by the setup."""
    if sid in places: return places[sid]
    return None if tool.get("vouched") else (sid, "setup", None)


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


def named(me, entries, places):
    """entries: (name, tool, sid, shared) in the order of precedence, the first of everyone's tools of one name winning as before. Gives an
    Offered, in the order of the entries: everyone's under the plain name; a place's under its plain name only when it alone has that name in
    any letter case and the name holds no "__", else under its full name. A name two tools would get is given to neither."""
    alike = {}                                                 # a plain name in lower case -> the ids of the tools that have it
    where = {e[1]["id"]: place_of(places, e[1], e[2]) for e in entries}
    for name, tool, _, _ in entries:
        alike.setdefault(name.lower(), {})[tool["id"]] = None
    called, by_name = [], {}                                   # (name, entry) in order; a name -> how many tools it would mean
    for e in entries:
        name, tool, sid, _ = e
        place = where[tool["id"]]
        if place is not None and (len(alike[name.lower()]) > 1 or "__" in name): name = full_name(name, place)
        if place is None and name in by_name: continue         # everyone's: the first of one name wins
        by_name.setdefault(name, set()).add(tool["id"])
        called.append((name, e))
    out = Offered()
    for name, (plain, tool, sid, shared) in called:
        if len(by_name[name]) > 1: out.refused[name] = [name]; continue
        place = where[tool["id"]]
        out[name] = (dict(tool, whose=whose(me, place)) if place else tool, sid, shared)
        if name != plain and plain not in by_name:
            out.refused.setdefault(plain, []).append(name)
    for plain, full in out.refused.items():                  # with everyone's names that differ from it only in letter case
        full[:] = sorted(set(full) | {n for n in out if n.lower() == plain.lower() and where[out[n][0]["id"]] is None})
    return out


def not_offered(found, name):
    """the refusal of a name the caller is not offered: 409 with the full names when the name means more than one tool"""
    if isinstance(found, Offered) and name in found.refused:
        raise errors.Fail(409, "%r names more than one tool: call one of %s" % (name, ", ".join(found.refused[name])),
                          names=found.refused[name], reason="ambiguous")
    raise errors.Fail(404, "no such tool %r for this caller" % name)


def told_whose(tool, answer):
    """a place's tool says whose it is in its answer"""
    if tool.get("whose") and isinstance(answer, dict): answer["whose"] = tool["whose"]
    return answer
