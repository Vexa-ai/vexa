"""What each Tool is called by, for one caller: two Packages may have called theirs the same."""

import re

from core.api.language.tool import GENERAL
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal


def called(tools, of_the_job=()):
    """The names for these Tools: ({name: Tool}, {a plain name that is given to none of them: [what to call instead]}).

    What is installed for everybody keeps its plain name. What a Group installed keeps it only while no other Tool has it, in whatever letters. So joining a
    Group never makes a name mean another Tool. of_the_job: the ids of those with a part in the job of the session. They come first: a job says plain names."""
    alike = {}
    for tool in tools:
        alike.setdefault(tool.body["name"].lower(), []).append(tool)
    taken, wanted = {name.lower() for name in GENERAL}, {}
    for tool in sorted(tools, key=lambda tool: (tool.id not in of_the_job, tool.group != ALL, not tool.trusted, tool.since, tool.id)):
        plain = tool.body["name"]
        alone = tool.group == ALL or len(alike[plain.lower()]) == 1
        name = plain if alone and plain.lower() not in taken and "__" not in plain else _full_name(tool)
        if name == plain:
            taken.add(plain.lower())
        wanted.setdefault(name, []).append(tool)
    names = {name if len(meant) == 1 else tool.id: tool for name, meant in wanted.items() for tool in meant}     # two full names alike: by their ids
    name_of = {tool.id: name for name, tool in names.items()}
    instead = {tool.body["name"]: sorted(name_of[other.id] for other in alike[tool.body["name"].lower()])
               for tool in tools if tool.body["name"] not in names}
    return names, instead


def found(names, instead, name):
    """The Tool a caller means, by its name or its id. A name that could mean several is never guessed."""
    if name in names:
        return name, names[name]
    for known, tool in names.items():
        if tool.id == name:
            return known, tool
    if name in instead:
        raise Refusal(409, "ambiguous", "Several Tools are called %s. Call one of these: %s." % (name, ", ".join(instead[name])), names=instead[name])
    raise Refusal(404, "not_found", "There is no such Tool for you.")


def in_words(tool):
    """What a person or a model reads to choose it. What a Package says is quoted and no longer than 300 signs: it is no word of the Brain. Of a Tool that is
    not everybody's the Brain says first whose it is."""
    said = quoted(tool.body.get("description") or "", 300)
    if tool.group == ALL:
        return said
    whose = "From the Package %s, of a Group you are in." % quoted(tool.package_name, 80) if tool.package_name else "Written by hand, in no Package."
    return "%s It says of itself: %s" % (whose, said)


def quoted(text, most):
    """A text of somebody else, between marks it cannot close itself."""
    clean = "".join(sign for sign in str(text) if sign.isprintable() and sign not in "«»")
    return "«%s»" % (clean if len(clean) <= most else clean[:most] + "…")


def _full_name(tool):
    """The name with its Package before it. The end of the Group's id tells two apart when one Package is installed at two Groups."""
    package = re.sub(r"[^a-z0-9_-]", "_", (tool.package_name or "tool").lower())
    return "%s__%s__%s" % (package, tool.body["name"], (tool.group or tool.id).replace("-", "")[-12:])
