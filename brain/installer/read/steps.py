"""Shared Steps put where they are used.

    class NoteDown(Steps):
        '''Writes down that something was asked, and ties it to a Node.'''
        title = Param()                    # must be given
        about = Param(default=None)        # left out, whatever it would fill is left out with it
        steps = [do.add_fact(node=node, body={"kind": "asked", "title": title}),
                 do.link(About, src=node, dst=about)]

`do.use(NoteDown, title="Recap this call")` is replaced by those steps with the places filled, before anybody else reads them. So a Tool
that uses shared Steps is the same as one written out."""
from dataclasses import replace

from installer import Refused
from installer.read.values import Call, Filled, Name, joined

LEFT_OUT = object()
LINKS, ENDS = ("do.link", "do.unlink"), ("src", "dst")      # a link with nothing at one of its ends is no link, so the whole step goes


def filled(steps, find, inside=()):
    """the list of steps with each do.use written out. `find`: a Name to its Word. `inside`: the Steps this list stands in already"""
    out = []
    for step in steps if isinstance(steps, list) else [steps]:
        out += used(step, find, inside) if isinstance(step, Call) and step.word == "do.use" else [step]
    return out


def used(use, find, inside):
    if len(use.given) != 1 or not isinstance(use.given[0], Name): raise Refused("miswritten", "do.use(<Steps>, <place>=<value>, ..)", use.where)
    name = use.given[0]
    shared = find(name, use.where)
    if shared.word != "Steps": raise Refused("miswritten", "%s is no Steps, so do.use cannot use it" % name.name, use.where)
    if name in inside: raise Refused("miswritten", "%s uses itself" % name.name, use.where)
    places = {place: param.named for place, param in shared.own.items()}
    values = given(use, shared.name, places)
    steps = [fill(step, values, use) for step in shared.said["steps"]]
    return filled([step for step in steps if step is not LEFT_OUT], find, (*inside, name))


def given(use, name, places):
    """{place: its value}. A default may name a place that stands above it"""
    refuse = lambda why: Refused("miswritten", "do.use(%s): %s" % (name, why), use.where)
    unknown = sorted(set(use.named) - set(places))
    if unknown: raise refuse("there is no place %s, only %s" % (", ".join(unknown), ", ".join(places)))
    values = {}
    for place, param in places.items():
        must, usual = "default" not in param, param.get("default")
        value = use.named.get(place)
        if value is None and place in use.named and (must or usual is not None):
            raise refuse("None leaves %s out, and it may not be left out" % place)
        if value is None and must: raise refuse("%s is missing" % place)
        if value is None: value = LEFT_OUT if usual is None else fill(usual, values, use)
        values[place] = value
    return values


def fill(value, values, use):
    """the value with its places filled. LEFT_OUT when nothing is left of it"""
    if isinstance(value, Filled): return values[value.name]
    if isinstance(value, dict): return {key: one for key, said in value.items() for one in [fill(said, values, use)] if one is not LEFT_OUT}
    if isinstance(value, list): return all_there([fill(one, values, use) for one in value], use)
    if isinstance(value, Call):
        first = [fill(one, values, use) for one in value.given]
        if value.word.startswith("do.") and any(one is LEFT_OUT for one in first): return LEFT_OUT
        if value.word in LINKS and any(fill(value.named.get(end), values, use) is LEFT_OUT for end in ENDS): return LEFT_OUT
        if value.word == "concat": return joined(all_there(first, use))
        return replace(value, given=all_there(first, use), named=fill(value.named, values, use))
    return value


def all_there(values, use):
    if any(one is LEFT_OUT for one in values):
        raise Refused("miswritten", "what may be left out stands after a name: `about=about`, or as a field", use.where)
    return values
