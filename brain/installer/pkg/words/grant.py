"""Who holds what on a record the package brings, in one form: `grants = [Grant(<holder>, <right>)]` on the object itself.

    a Collection   Grant("automations:<folder>", "see")            another package's automations read what is filed in it
                   Grant("automation-identity:<uuid>", "see")      the same, for an identity the running brain already had
    a Group        Grant("own automation", "member")               the package's own automation is in it
    a Seeded       Grant("everyone", "see")                        that one record is seen by everyone

No other holder or right can be said on an object: a person, or the right to change, is never given by a package. Each line means what
the older word on that object means (readers, members, public) and is read into it, so there is one rule for both and one record made.
"""
import ast

from pkg.read import Refused, call_parts

FORMS = {"Collection": ("readers", "an automation of another package", "see"),
         "Group": ("members", "own automation", "member"),
         "Seeded": ("public", "everyone", "see")}


def read_grants(node, word, where):
    """The older word these lines stand for on this object, and its value"""
    older, allowed, right = FORMS[word]
    lines = node.elts if isinstance(node, ast.List) else []
    pairs = []
    for line in lines:
        name, given, named = call_parts(line, where)
        if name != "Grant" or named or len(given) != 2 or not all(isinstance(one, str) for one in given):
            raise Refused('%s: grants is a list of Grant("<holder>", "<right>")' % where)
        pairs.append(tuple(given))
    if not pairs:
        raise Refused('%s: grants is a list of Grant("<holder>", "<right>"), at least one' % where)
    holders = [holder for holder, _ in pairs]
    if word == "Collection":
        fits = all(holder.startswith(("automations:", "automation-identity:")) for holder in holders)
        value = [("@identity:" if holder.startswith("automations:") else "@seed:") + holder for holder in holders]
    else:
        fits, value = holders == [allowed], ["@automation"] if word == "Group" else True
    if not fits or {given for _, given in pairs} != {right}:
        raise Refused('%s: on a %s a package gives only %s the right "%s"' % (where, word, allowed, right))
    return older, value


def set_once(spec, name, value, where):
    """A class says a grant once: by its older word or by grants, never by both"""
    if name in spec:
        raise Refused("%s: %s is said twice, by its own word or by grants: keep one" % (where, name))
    spec[name] = value
