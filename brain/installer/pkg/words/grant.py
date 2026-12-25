"""Who holds what on a record the package brings, in one form: `grants = [Grant(<holder>, <right>)]` on the object itself.

    a Collection   Grant("automations:<folder>", "see")            another package's automations read what is filed in it
                   Grant("automation-identity:<uuid>", "see")      the same, for an identity the running brain already had
                   Grant("group:<Class>", "see" or "change")       a Group this same package declares, by its class name
    a Group        Grant("own automation", "member")               the package's own automation is in it
    a Seeded       Grant("everyone", "see")                        that one record is seen by everyone

No other holder or right can be said on an object: a person, a core group or a group of another package is never given a right by a
package, and only its own Group may change its own Collection. Who is in that Group is decided by consent or by the operator, never here.
A Group that may change a Collection files into it, changes what is filed there, and may give others the right to see or change it, as
everybody who holds that right in the core. The release lists the rights its Groups hold (`rights`), as it lists its members and what
everyone sees, so that a brain that reads the list ends what a later version names no more. A brain that does not read it yet leaves the
right in force until whoever gave it, or a member of the Group, ends it.
Each other line means what the older word on that object means (readers, members, public) and is read into it, so there is one rule for
both and one record made.
"""
import ast
import re

from pkg.read import Refused, call_parts

FORMS = {"Collection": ("readers", "an automation of another package", "see"),
         "Group": ("members", "own automation", "member"),
         "Seeded": ("public", "everyone", "see")}


OWN_GROUP = re.compile(r"group:([A-Z][A-Za-z0-9]{0,63})")          # a Group of the same package, by its class name


def read_grants(node, word, where):
    """What these lines say on this object: [(a word of its class, its value)], the older word they stand for, and `groups`"""
    lines = node.elts if isinstance(node, ast.List) else []
    pairs = []
    for line in lines:
        name, given, named = call_parts(line, where)
        if name != "Grant" or named or len(given) != 2 or not all(isinstance(one, str) for one in given):
            raise Refused('%s: grants is a list of Grant("<holder>", "<right>")' % where)
        pairs.append(tuple(given))
    if not pairs:
        raise Refused('%s: grants is a list of Grant("<holder>", "<right>"), at least one' % where)
    if word == "Collection":
        groups = [(OWN_GROUP.fullmatch(holder).group(1), given) for holder, given in pairs if OWN_GROUP.fullmatch(holder)]
        pairs = [(holder, given) for holder, given in pairs if not OWN_GROUP.fullmatch(holder)]
        if len({name for name, _ in groups}) != len(groups) or not {given for _, given in groups} <= {"see", "change"}:
            raise Refused('%s: a Group is named once, with the right "see" or "change"' % where)
        if groups:
            return [("groups", groups)] + (older_word(pairs, word, where) if pairs else [])
    return older_word(pairs, word, where)


def older_word(pairs, word, where):
    """The one older word these pairs stand for on this object, and its value"""
    older, allowed, right = FORMS[word]
    holders = [holder for holder, _ in pairs]
    if word == "Collection":
        fits = all(holder.startswith(("automations:", "automation-identity:")) for holder in holders)
        value = [("@identity:" if holder.startswith("automations:") else "@seed:") + holder for holder in holders]
    else:
        fits, value = holders == [allowed], ["@automation"] if word == "Group" else True
    if not fits or {given for _, given in pairs} != {right}:
        raise Refused('%s: on a %s a package gives only %s the right "%s"%s' % (
            where, word, allowed, right, ', and its own Group ("group:<Class>") "see" or "change"' if word == "Collection" else ""))
    return [(older, value)]


def set_once(spec, name, value, where):
    """A class says a grant once: by its older word or by grants, never by both"""
    if name in spec:
        raise Refused("%s: %s is said twice, by its own word or by grants: keep one" % (where, name))
    spec[name] = value
