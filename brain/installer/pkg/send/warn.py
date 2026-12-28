"""What a release brings with it that a line with a key does not show: who may write, see or act later because of it.

The brain's answer lists whose rights move with the install itself, and says nothing of what follows from a record once it is there.
"""
import json

from pkg.release import rights_of_tool, rights_of_type

WRITE_RULE = "write.rule:"           # a declaration at such a key says who else may write a kind
ACCOUNT, NEW, RIGHT = "account.", "account.new:", "account.right:"      # what every person's account holds, and who has a right to it


def said_later(changes, moves):
    """`moves`: {(package, key): new | changed} of the records to speak of"""
    for change in changes:
        come = [(record["body"], moves[change.package, record["key"]]) for record in change.records if (change.package, record["key"]) in moves]
        yield from as_the_package(change.package, [body for body, _ in come])
        for body, how in come:
            yield from of_a_record(change.package, body, how)


def ends(changes, answer):
    """An ended package takes with it what its setup holds, whoever wrote it"""
    gone = {one["package"] for one in answer.changes if one["change"] == "gone"}
    for change in changes:
        if not change.records and change.package in gone:
            yield end_of(change)


def end_of(change):
    return ("%s ends with everything filed in its setup: its automations, which may end the copies they keep for people, and "
            "what people filed there themselves" % change.package)


def of_a_record(package, body, how):
    kind, name = body.get("kind"), body.get("name")
    if kind == "Automation" and "for_each" in (body.get("trigger") or {}):
        yield "%s: %s runs over the records there are: %s" % (package, name, json.dumps(body["trigger"]["for_each"]))
    if kind == "GlobalDeclaration" and str(body.get("key")).startswith(WRITE_RULE):
        yield "%s widens who may write: %s" % (package, body["key"])
    if kind == "GlobalDeclaration" and str(body.get("key")).startswith(ACCOUNT):
        yield "%s: on every person's account, those there are too: %s" % (package, on_an_account(body["key"], body.get("value")))
    if kind == "Tool" and rights_of_tool(body):
        yield "%s: the tool %s moves rights when it is used: %s" % (package, name, ", ".join(rights_of_tool(body)))
    if kind == "Type" and how == "new" and rights_of_type(body):
        yield "%s: more than who made a %s may have rights on it: %s" % (package, name, json.dumps(rights_of_type(body), sort_keys=True))


def as_the_package(package, bodies):
    """An automation acts as the package's own identity, with the rights that one has, and not as the person whose record it is about"""
    for kind, does in (("Automation", "runs"), ("Mapping", "writes what comes from outside")):
        names = [str(body.get("name")) for body in bodies if body.get("kind") == kind]
        if names:
            yield "%s %s as the package's own identity, not as a person: %s" % (package, does, ", ".join(names))


def on_an_account(key, value):
    """Whom a declaration gives what of each person's account. One that is not understood is shown as it is."""
    value = value if isinstance(value, dict) else {"value": value}
    if key.startswith(NEW) and all(isinstance(one, dict) for one in value.get("rights") or ()):
        what = json.dumps(key[len(NEW):], ensure_ascii=False)
        said = ["%s may %s its %s" % (holder(one.get("group")), one.get("kind"), what) for one in value.get("rights") or ()]
        said += ["its %s is filed in %s, and seen by whoever sees that" % (what, holder(one)) for one in value.get("in") or ()]
        return "; ".join(said) or "it gets a %s, to which nobody else is given a right" % what
    if key.startswith(RIGHT) and ":" in key[len(RIGHT):]:
        what, _, who = key[len(RIGHT):].partition(":")
        return "%s may %s its %s" % (holder(who), value.get("kind"), json.dumps(what, ensure_ascii=False))
    return "%s is %s" % (key, json.dumps(value, ensure_ascii=False, sort_keys=True))


def holder(name):
    """`@seed:meetings:group` as its key, `@identity:automations:calls` as whose identity it is"""
    name = str(name)
    if name == "all":
        return "everyone"
    if name.startswith("@seed:"):
        return name[len("@seed:"):]
    if name.startswith("@identity:"):
        return "the identity of " + name[len("@identity:"):]
    return name
