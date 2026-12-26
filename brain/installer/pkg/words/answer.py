"""Meta answer: a person answers a record of the Type with one press, on the core's own page (core/api/signin/confirm.py).

    class Meta:
        answer = {"open": "open", "to": "answered", "choices_by": "ask", "choices": {"decision": ["Yes", "No"], "design": ["Approve"]},
                  "approves": "approves", "approves_for": ["design"], "hash_field": "text", "unblocks": "waits", "unblocks_link": "WaitsOn"}

open, to        what the field `status` says while the record waits for its answer, and after it
choices_by      the field that says what is asked
choices         {a value of that field: the buttons}
approves        the field {node, rev or sha256} that names what the press approves; the press binds that text
approves_for    the values of choices_by whose press is refused when nothing is named
hash_field      the field of the approved record that is read and bound (without it: text)
unblocks        the field with the id of a record that waits for the answer
unblocks_link   the LinkKind from that record to this one; without that link the press is refused

The page passes over a record whose Type it cannot read, and says only that it cannot be answered. So each word is checked here.
"""
import re

from pkg.read import Refused
from .link import link_code_of

NEEDED = {"open", "to", "choices_by", "choices"}
WORDS = NEEDED | {"approves", "approves_for", "hash_field", "unblocks", "unblocks_link"}
CHOICE, A_BUTTON = re.compile(r"[A-Za-z][A-Za-z ]{0,39}"), "one to forty letters and spaces"      # what the page takes for one


def answer_words(packages, package, said, fields, where):
    """Meta answer -> the Type body's `answer`, its LinkKind as the code that the core keeps"""
    where += ": Meta answer"
    if not isinstance(said, dict) or not NEEDED <= set(said) <= WORDS:
        raise Refused("%s holds %s, and may hold %s" % (where, ", ".join(sorted(NEEDED)), ", ".join(sorted(WORDS - NEEDED))))
    for word in ("choices_by", "approves", "unblocks"):
        if word in said and (not isinstance(said[word], str) or said[word] not in fields):
            raise Refused("%s: %s names %r, which is no field of it" % (where, word, said[word]))
    values_of(fields, "status", [said["open"], said["to"]], where)
    if said["open"] == said["to"]:
        raise Refused("%s: open and to are the same, so an answered record would stay open" % where)
    choices = said["choices"]
    if not isinstance(choices, dict) or not choices or not all(
            isinstance(buttons, list) and buttons and all(isinstance(one, str) and CHOICE.fullmatch(one) for one in buttons)
            and len({one.lower() for one in buttons}) == len(buttons) for buttons in choices.values()):
        raise Refused("%s: choices is {a value of %s: its buttons}, each button %s, none twice" % (where, said["choices_by"], A_BUTTON))
    values_of(fields, said["choices_by"], list(choices), where)
    if "approves_for" in said:
        if "approves" not in said or not isinstance(said["approves_for"], list) or not said["approves_for"] or not all(
                isinstance(one, str) and one in choices for one in said["approves_for"]):
            raise Refused("%s: approves_for lists values that choices has, and needs approves" % where)
    if "hash_field" in said and ("approves" not in said or not isinstance(said["hash_field"], str) or not said["hash_field"].isidentifier()):
        raise Refused("%s: hash_field names a field of the approved record, and needs approves" % where)
    out = dict(said)
    if "unblocks_link" in said:
        if "unblocks" not in said or not isinstance(said["unblocks_link"], str):
            raise Refused("%s: unblocks_link names a LinkKind, and needs unblocks" % where)
        out["unblocks_link"] = link_code_of(packages, package, said["unblocks_link"], where)
    return out


def values_of(fields, name, values, where):
    """Refused unless the field is there and can hold each value"""
    field = fields.get(name)
    if not isinstance(field, dict):
        raise Refused("%s: the Type has no field %s" % (where, name))
    for value in values:
        if not isinstance(value, str) or not value or ("values" in field and value not in field["values"]):
            raise Refused("%s: %s cannot be %r" % (where, name, value))
