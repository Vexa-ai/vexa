"""What a Tool asks for: is each input described so that it can be judged when the Tool is called. core/api/tools/inputs.py judges by the same words.

A pattern is run by Python on what a person sent, and Python knows no limit of time for it: some take years on a short text. So what a pattern may be is
limited instead, by the number of ways it can be laid over the longest text it may meet."""

import math
import re

from core.api.language import check_value as form

TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list, "null": type(None)}
LONGEST_FOR_A_PATTERN, LONGEST_PATTERN = 1000, 1000                       # letters of the text it is run on, and of the pattern itself
WAYS = 10000000                                                           # some seconds at the worst; reckoned, not measured

ONE_LETTER = re.compile(r"\\.|\[\^?\]?(?:\\.|[^\]\\])*\]", re.DOTALL)     # what stands for one letter: \d, or a class such as [a-z*]
REFERS_BACK = re.compile(r"\\[1-9]")
REPEATED_GROUP = re.compile(r"\)(?:[*+]|\{)")
OTHER_GROUP = re.compile(r"\(\?(?!:|=|!|<=|<!|P<|i\))")                   # among them a comment, which could hide what follows it
REPEAT = re.compile(r"(?P<sign>[*+?])[?+]?|\{(?P<least>[0-9]*)(?P<more>,?)(?P<most>[0-9]*)\}[?+]?")


def check(said, place):
    """The whole input_schema of a Tool."""
    if not isinstance(said, dict) or said.get("type") != "object": return place.say("is a JSON schema of an object")
    inputs, required = said.get("properties", {}), said.get("required", [])
    if not isinstance(inputs, dict): return place.at("properties").say("is an object")
    for name, one in inputs.items(): _input(one, place.at("properties").at(name))
    # An agent sends its inputs and the version it read side by side, so this name is taken out before the inputs are looked at.
    if "open_rev" in inputs: place.at("properties").say("open_rev is where every call says which version of the open Node was read, and no input")
    if not isinstance(required, list): return place.at("required").say("is a list")
    for name in required:
        if not isinstance(name, str) or name not in inputs: place.at("required").say("there is no input %s" % str(name)[:100])


def may_run(pattern, longest):
    """* Is it sure that looking for this pattern in a text of at most `longest` letters comes to an end soon."""
    if type(longest) is not int or longest > LONGEST_FOR_A_PATTERN or len(pattern) > LONGEST_PATTERN: return False
    if any(REFERS_BACK.fullmatch(one) for one in ONE_LETTER.findall(pattern)): return False
    plain = ONE_LETTER.sub("x", pattern)
    if REPEATED_GROUP.search(plain) or OTHER_GROUP.search(plain) or _ways(plain, longest) > WAYS: return False
    try: re.compile(pattern)
    except (re.error, OverflowError, RecursionError): return False
    return True


def _input(said, place):
    """One input, or each member of a list. A word that is not known here only tells whoever fills it in."""
    if not isinstance(said, dict): return place.say("is an object")
    for word, check_word in WORDS.items():
        if word in said: check_word(said[word], place.at(word))
    if isinstance(said.get("pattern"), str) and not may_run(said["pattern"], said.get("maxLength")):
        place.at("pattern").say("could take too long, or is no pattern: it needs a maxLength of at most %d, repeats no group, refers back to none, "
                                "and has few repeats for so long a text" % LONGEST_FOR_A_PATTERN)


def _ways(plain, longest):
    """At most so many ways to lay it over the text: from each letter, unless it holds to the beginning; each repeat as often as it can; each side of a |."""
    anywhere = not plain.startswith("^") or "|" in plain
    ways = (longest + 1 if anywhere else 1) * 2 ** plain.count("|")
    for repeat in REPEAT.finditer(plain.replace("(?", "(")): ways *= _times(repeat, longest)
    return ways


def _times(repeat, longest):
    """How many lengths one repeat can have."""
    if repeat["sign"]: return 2 if repeat["sign"] == "?" else longest + 1
    if not repeat["more"]: return 1
    most = min(int(repeat["most"] or longest), longest)
    return max(most - int(repeat["least"] or 0), 0) + 1


def _type(said, place):
    for one in said if isinstance(said, list) and said else [said]:
        if not isinstance(one, str) or one not in TYPES: place.say("is one of %s, or a list of them" % ", ".join(TYPES))


def _number(said, place):
    if type(said) not in (int, float) or not math.isfinite(said): place.say("is a number")


def _enum(said, place):
    if not isinstance(said, list) or not said: place.say("is a list of what may be said")


WORDS = {
    "type": _type, "enum": _enum, "secret": form.yes_or_no, "pattern": form.text_of(0, LONGEST_PATTERN), "minimum": _number, "maximum": _number, "items": _input,
    **dict.fromkeys(("minLength", "maxLength", "minItems", "maxItems"), form.number_from(0))}
