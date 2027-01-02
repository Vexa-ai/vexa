"""What is wrong in a value as it is written, before it is ever worked out. And the forms that names, ids and paths have in all that is written.

A check goes through what was written with a Place in its hand, notes there what is wrong, and goes on. So a person sees all of it at once."""

import math
import re

from core.api.language.functions import (ANYTHING, GIVEN_NAME, LIST, NEW_NAME, NOTHING, NUMBER, PATH, SETTING, TEXT, TIME, WRITTEN_OUT, YES_OR_NO,
                                         is_a, time)
from core.api.language.value import DEEP, OPERATIONS, PARTS, is_operation, is_too_large

ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SEED = re.compile(r"@seed:[a-z0-9][a-z0-9:_.-]{0,127}")                   # a Node a Package brings; the installer puts the id in its place
NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")                           # of a Connection, a Tool
CALL = re.compile(r"(?!(.*[._-])?send([._-]|$))" + NAME.pattern)                 # of a Connection. None sends, for the Broker takes none that does: mail and messages are drafts
FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
SETTING_KEY = re.compile(r"([a-z][a-z0-9]{0,39}\.)?[a-z][a-z0-9_]{0,63}")      # that of a Package stands under its name: meetings.ready_before
KIND = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
LINK = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
WORD = re.compile(r"[a-z][a-z_]{0,31}")
INPUT = re.compile(r"(?ai)(?!.*(cookie|session)|send(updates|notifications)$)[a-z_][a-z0-9_.-]{0,63}")     # what is sent to a service, as the Broker takes it
WAY = re.compile(r"[A-Za-z_$][A-Za-z0-9_$-]{0,63}(\.[A-Za-z_$][A-Za-z0-9_$-]{0,63}){0,7}")

DEEPEST = 64                                                              # things inside each other: far more than anybody writes, far less than stops Python
MOST_IN_ONE = 32                                                           # fields in one object of values, or things in one list of a Step: more is a table, and belongs into Nodes of its own
MOST_TOLD, LONGEST_NAME = 100, 100                                        # faults that are told, and letters of a name in a place: whoever writes nonsense gets no book of it


def looked_through(said, look):
    """What a check of the whole finds. Too many things inside each other are said first: nothing could look through them."""
    place = Place()
    if is_too_deep(said): place.say("has more than %d things inside each other" % DEEPEST)
    else: look(place)
    return place.wrong


class Place:
    """Where one is in what was written, what may be read there, and all that was found wrong so far."""

    def __init__(self, where="", wrong=None, roots=None, in_tool=False):
        self.where, self.wrong, self.roots, self.in_tool = where, [] if wrong is None else wrong, roots, in_tool

    def at(self, name):
        name = str(name)[:LONGEST_NAME]
        return Place("%s.%s" % (self.where, name) if self.where else name, self.wrong, self.roots, self.in_tool)

    def reading(self, roots): return Place(self.where, self.wrong, roots, self.in_tool)
    def of_tool(self): return Place(self.where, self.wrong, self.roots, True)

    def say(self, why):
        if len(self.wrong) < MOST_TOLD: self.wrong.append({"where": self.where, "why": why})


# ---- The parts of a form. Each is a check: what was said, and its place.

def object_of(needs, may=None):
    """An object with these fields, each with its check, and no others."""
    known = {**needs, **(may or {})}

    def check(said, place):
        if not isinstance(said, dict): return place.say("is an object")
        for name in needs:
            if name not in said: place.say("has no %s" % name)
        for name, inner in said.items():
            if name in known: known[name](inner, place.at(name))
            else: place.at(name).say("is not known here")
    return check


def list_of(check, least=1, most=None, each_once=False):
    """each_once: each is compared with all before it, so such a list has a `most`. One that is too long is not looked through."""
    def look(said, place):
        if not isinstance(said, list): return place.say("is a list")
        if len(said) < least or most and len(said) > most: return place.say("has %d to %d of them" % (least, most) if most else "is empty")
        if each_once and any(one in said[:number] for number, one in enumerate(said)): place.say("names one twice")
        for number, one in enumerate(said): check(one, place.at(number))
    return look


def text_like(form, what):
    def check(said, place):
        if not isinstance(said, str) or not form.fullmatch(said): place.say("is %s" % what)
    return check


def text_of(least, most):
    def check(said, place):
        if not isinstance(said, str) or not least <= len(said) <= most: place.say("is a text of %d to %d letters" % (least, most))
    return check


def number_from(least, most=None):
    def check(said, place):
        if type(said) is not int or said < least or most and said > most:
            place.say("is a whole number, %s" % ("%d to %d" % (least, most) if most else "at least %d" % least))
    return check


def one_of(*words):
    def check(said, place):
        if said not in words: place.say("is %s" % " or ".join(words))
    return check


def yes_or_no(said, place):
    if not isinstance(said, bool): place.say("is true or false")


def true(said, place):
    if said is not True: place.say("is true, or is left out")


def either(is_first, first, second):
    return lambda said, place: (first if is_first(said) else second)(said, place)


def operation(said, place):
    """A value that is worked out: written out as it is, it would mean nothing here."""
    if is_operation(said): value(said, place)
    else: place.say("is an operation")


field, kind, link = text_like(FIELD, "the name of a field"), text_like(KIND, "a Kind"), text_like(LINK, "the name of a kind of link")
setting = text_like(SETTING_KEY, "the name of a Setting")
word = text_like(WORD, "one word in small letters")
way, path = one_of("out", "in"), text_like(WAY, "names with dots between them")
node_written_out = text_like(re.compile("%s|%s" % (ID.pattern, SEED.pattern)), "an id or @seed:<name>")
name_or_value = either(is_operation, operation, text_like(NAME, "a name in small letters, or an operation"))
call_or_value = either(is_operation, operation, text_like(CALL, "the name of a call, never of one that sends, or an operation"))


def fields(said, place):
    """Fields of a Node, each a value."""
    if not isinstance(said, dict): return place.say("is an object")
    if len(said) > MOST_IN_ONE: place.say("has at most %d fields" % MOST_IN_ONE)
    for name, inner in said.items():
        field(name, place.at(name))
        value(inner, place.at(name))


def plain(said, place):
    """A value with no operation in it."""
    if any(True for _ in _operations_in(said)): place.say("is written out, with no operation in it")
    else: value(said, place)


def input_name(said, place):
    text_like(INPUT, "a name of what is sent: no sign-in of a browser, and nothing by which the service itself sends mail")(said, place)


# ---- A value

def value(said, place, given=frozenset(), inside=False):
    """Notes what is wrong in a value, and says of which kind it is. given: the names that map and filter gave around it."""
    if is_operation(said):
        if not inside and is_too_large(said):
            place.say("has more than %d operations and arguments, or more than %d inside each other" % (PARTS, DEEP))
            return ANYTHING
        return _operation(said, place, given)
    if isinstance(said, dict) and "op" in said and len(said) <= 2: place.say("is not whole: an operation is {op, args}")
    if isinstance(said, float) and not math.isfinite(said): place.say("is a number too great to be kept")
    parts = said.items() if isinstance(said, dict) else enumerate(said) if isinstance(said, list) else ()
    for name, inner in parts: value(inner, place.at(name), given, inside)
    return next((kind for kind in (YES_OR_NO, NUMBER, TEXT, LIST) if is_a(kind, said)), None)


def every_operation(said):
    """All of them, those inside others too."""
    for one in _operations_in(said):
        yield one
        yield from every_operation(one["args"])


def _operation(said, place, given):
    name, args = said["op"], said["args"]
    known = OPERATIONS.get(name) if isinstance(name, str) else None
    if known is None:
        place.say("there is no operation %s" % str(name)[:40])
        return ANYTHING
    if not isinstance(args, list) or not known.fewest <= len(args) <= known.most:
        place.say("%s takes %s" % (name, "%d arguments" % known.most if known.fewest == known.most else "%d to %d arguments" % (known.fewest, known.most)))
        return known.gives
    for number, arg in enumerate(args):
        kind, here = known.kind_at(number), place.at("%s.%d" % (name, number))
        if kind in WRITTEN_OUT: _written_out(kind, arg, here, given, begins=name == "get")
        else: _argument(kind, arg, here, given | {args[1]} if NEW_NAME in known.takes and number == 2 and isinstance(args[1], str) else given)
    return known.gives


def _argument(kind, arg, place, given):
    """Only what can never fit is wrong here. What a path gives is known only when it is read."""
    found = value(arg, place, given, inside=True)
    if kind != ANYTHING and found != ANYTHING and found not in ((NUMBER, TEXT) if kind == TIME else (kind,)): place.say("is never %s" % kind)
    elif kind == TIME and not is_operation(arg) and time.microseconds(arg) is NOTHING: place.say("is no time with its zone")


def _written_out(kind, arg, place, given, begins):
    """begins: this path begins with one of the words of its place, and does not go on from a value."""
    if kind == PATH:
        path(arg, place)
        if begins and place.roots is not None and isinstance(arg, str) and arg.split(".")[0] not in place.roots:
            place.say("%s cannot be read here, only %s" % (arg.split(".")[0], ", ".join(sorted(place.roots))))
    elif kind == GIVEN_NAME and arg not in given: place.say("no map or filter around it gives this name")
    elif kind == NEW_NAME: field(arg, place)
    elif kind == SETTING: setting(arg, place)


def _operations_in(said):
    """The outermost operations in what was written."""
    to_do = [said]
    while to_do:
        one = to_do.pop()
        if is_operation(one): yield one
        elif isinstance(one, (dict, list)): to_do += one.values() if isinstance(one, dict) else one


def is_too_deep(said):
    """* Asked without going down with it, so it holds for any depth, and without a list of all that is in it, which would take more memory than the thing itself."""
    ways = [iter((said,))]                                                # one for each level it is in now
    while ways:
        for one in ways[-1]:
            if len(ways) > DEEPEST: return True
            if isinstance(one, (dict, list)):
                ways.append(iter(one.values() if isinstance(one, dict) else one))
                break
        else: ways.pop()
    return False
