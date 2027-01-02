"""The kinds of link: the database has a number for each, people and Packages say a name."""

from core.api.language import links
from core.api.nodes.asked import refuse
from core.api.request.forms import THE_WORKER
from core.api.request.remembered import Memory
from core.api.request.transaction import as_caller

SEE, LIES_IN = links.NUMBERS["see"], links.NUMBERS["lies_in"]
IN = links.NUMBERS["in"]
RIGHTS = tuple(links.NUMBERS[name] for name in links.RIGHTS)                    # of an Account or a Group, in a Group
OF_PACKAGES = 100                                                               # those that Packages declared have a number from here up, as in shared/contracts/package/package.schema.json#code/minimum

_FRESH, _KEPT = Memory(5), Memory(60)            # those the Packages declared; as with the Settings (settings.py)


def number_of_packages(name) -> int:
    """The number of a kind of link that a Package declared. A way through the Nodes goes along those alone: a ladder of Rights or of Groups is told to nobody."""
    number = number_of(name)
    if number < OF_PACKAGES: raise refuse("this goes only along the links that Packages declared, and %s is none" % name)
    return number


def names(fresh=False):
    """{number: name} of every kind there is. `fresh`: ask again when they are older than a few seconds. Whoever is going to need them inside a write
    says it before the write begins: inside it no second one may be opened."""
    declared = (_FRESH if fresh else _KEPT).get("names")
    if declared is None:                         # {} is an answer: a Brain without Packages has no kinds but the Brain's own
        declared = _ask()
    return {**declared, **{number: name for name, number in links.NUMBERS.items()}}


def _ask():
    with as_caller(THE_WORKER) as base:
        declared = {number: name for number, name in base.execute("SELECT code, name FROM core_link_names()")}
    _FRESH.keep("names", declared), _KEPT.keep("names", declared)
    return declared


def number_of(name):
    """The number for a name. A name of a Package never stands for a Right: those have the names above, and an install refuses a second one. Asked before a
    write begins, never inside it: a name that is not remembered is asked for once more, for an install may have brought it a moment ago."""
    if isinstance(name, str) and name in links.NUMBERS:
        return links.NUMBERS[name]
    for known in (lambda: names(fresh=True), _ask):
        number = next((number for number, said in known().items() if said == name), None)
        if number is not None:
            return number
    raise refuse("there is no kind of link %s" % str(name)[:100])
