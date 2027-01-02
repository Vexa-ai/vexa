"""What was filled in: is something missing or wrong. A Tool says what it asks for as a JSON schema; the part of that which Tools use is judged here."""

import re

from core.api.language.input_form import TYPES, may_run
from core.api.request.refusal import Refusal

IN_WORDS = {"string": "a text", "integer": "a whole number", "number": "a number", "boolean": "true or false", "object": "an object", "array": "a list",
            "null": "nothing"}


def check_inputs(tool, inputs):
    """All that is missing or wrong, in plain words: [{name, why}]. Empty: it can be done. `tool` is the text of a Tool, or anything with its `input_schema`."""
    schema = tool.get("input_schema") or {}
    if not isinstance(inputs, dict):
        return [{"name": "inputs", "why": "is an object: the name of each input, and what it is"}]
    known = schema.get("properties") or {}
    missing = [{"name": name, "why": with_its_text(known.get(name), "is missing")} for name in schema.get("required") or () if name not in inputs]
    unknown = [{"name": str(name)[:100], "why": "is no input of this Tool"} for name in inputs if name not in known]
    wrong = [{"name": name, "why": with_its_text(known[name], why)} for name, value in inputs.items() if name in known for why in [_why_wrong(known[name], value)] if why]
    return missing + unknown + wrong


def with_its_text(form, why):
    """* With what the Tool says of this input: whoever filled it in wrongly reads there how to come by it."""
    says = (form or {}).get("description")
    return "%s: %s" % (why, says.rstrip(".")) if isinstance(says, str) and says else why


def text_of_input(tool, said):
    """The name of the input that this value of a Step reads, and what the Tool tells of it; "" when it is no input, or nothing is told."""
    path = said["args"][0] if isinstance(said, dict) and said.get("op") == "get" else ""
    name = path.partition("inputs.")[2]
    text = (tool["input_schema"].get("properties", {}).get(name) or {}).get("description")
    return "%s: %s" % (name, text) if text else ""


def refuse_wrong(wrong):
    """The refusal with that whole list, when there is anything in it."""
    if wrong:
        raise Refusal(400, "invalid", in_a_sentence(wrong), inputs=wrong)


def in_a_sentence(wrong): return " ".join("%s %s." % (one["name"], one["why"]) for one in wrong)


def _why_wrong(form, value):
    """What is wrong with one value, or None."""
    types = form.get("type") or []
    types = types if isinstance(types, list) else [types]
    if types and not any(_is_a(type, value) for type in types):
        return "is not %s" % " or ".join(IN_WORDS.get(type, "something known") for type in types)
    if "enum" in form and value not in form["enum"]:
        return "is not one of %s" % ", ".join(map(str, form["enum"]))
    if isinstance(value, str):
        return _wrong_text(form, value)
    if isinstance(value, list):
        return _wrong_list(form, value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _wrong_number(form, value)
    return None


def _is_a(type, value):
    """In Python true is a number too; here it is not."""
    return isinstance(value, TYPES.get(type, ())) and not (isinstance(value, bool) and type in ("integer", "number"))


def _wrong_text(form, value):
    longest = form.get("maxLength")
    if longest is not None and len(value) > longest:
        return "has %d characters, at the most it may have %d" % (len(value), longest)
    if len(value) < form.get("minLength", 0):
        return "has %d characters, at the least it has %d" % (len(value), form["minLength"])
    pattern = form.get("pattern")
    if pattern is None:
        return None
    if not may_run(pattern, longest):
        return "cannot be checked: the Tool asks for a form that is not safe to look for. Tell whoever wrote the Tool"
    return None if re.search(pattern, value) else "does not have the form %s" % pattern


def _wrong_list(form, value):
    if len(value) > form.get("maxItems", len(value)):
        return "has %d entries, at the most it may have %d" % (len(value), form["maxItems"])
    if len(value) < form.get("minItems", 0):
        return "has %d entries, at the least it has %d" % (len(value), form["minItems"])
    for place, entry in enumerate(value, 1):
        why = _why_wrong(form.get("items") or {}, entry)
        if why:
            return "entry %d %s" % (place, why)
    return None


def _wrong_number(form, value):
    if value > form.get("maximum", value):
        return "is %s, at the most it may be %s" % (value, form["maximum"])
    if value < form.get("minimum", value):
        return "is %s, at the least it is %s" % (value, form["minimum"])
    return None
