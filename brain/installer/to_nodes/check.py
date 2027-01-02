"""Is it written correctly? The core's own language is asked, and the forms of shared/contracts. There is no second copy of the rules here."""
import functools
import json
import os
import re
import uuid

import jsonschema

from core.api.language import automation, check_value, condition, mapping, tool
from core.api.language.functions import ANYTHING, LIST, NUMBER, TEXT, TIME, YES_OR_NO
from core.api.language.value import OPERATIONS
from installer import Refused

CONTRACTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "shared", "contracts")
MARK = re.compile(r"@(?:seed|identity):[A-Za-z0-9_:/.\-]+|@broker|@setup")
ASKS = {"Automation": automation.check_automation, "Mapping": mapping.check_mapping, "Tool": functools.partial(tool.check_tool, shared=True, of_package=True)}


def with_ids(body):
    """the body as the Brain will hold it, an id in the place of each mark: of the same mark the same, for two places must be two"""
    return json.loads(MARK.sub(lambda mark: str(uuid.uuid5(uuid.NAMESPACE_URL, mark[0])), json.dumps(body)))


def checked(body, word, required_of=None):
    """the body itself, when the core can run it. `word`: what it was made of, for where the mistake is. `required_of`, for a Tool: the fields that a Kind
    requires, for what is made without one is never kept"""
    say(ASKS[body["kind"]](with_ids(body), **({"required_of": required_of} if required_of else {})), word)
    return body


def refuse_what_never_fits(body, word):
    """An input of a Tool that is of another kind than the operation takes: it gives nothing then and says nothing, each time. The core cannot tell, for to it
    an input is a path like any other"""
    gives = {"integer": (NUMBER, TIME), "string": (TEXT, TIME), "array": (LIST,), "boolean": (YES_OR_NO,)}
    fits = {"inputs.%s" % name: (*gives[one["type"]], ANYTHING) for name, one in body["input_schema"]["properties"].items() if one.get("type") in gives}
    for one in check_value.every_operation(body):
        for number, arg in enumerate(one["args"]):
            path, kind = arg["args"][0] if isinstance(arg, dict) and arg.get("op") == "get" else None, OPERATIONS[one["op"]].kind_at(number)
            if path in fits and kind not in fits[path]: word.refuse("%s takes %s, and %s is none" % (one["op"], kind, path))


def refuse_strange_search(where, word):
    """what the Brain makes ready and hands to the database, which knows fewer operations"""
    where = with_ids(where)
    say(check_value.looked_through(where, lambda place: condition.check_search(where, place)), word)


def say(wrong, word):
    if wrong: raise Refused("miswritten", "%s: %s" % (word.name, "; ".join("%s %s" % (one["where"], one["why"]) for one in wrong[:5])), word.where)


# ---- The forms of shared/contracts

@functools.cache
def of_contract(path):
    """what a contract says, a form or a list, such as `api/kinds.json`"""
    with open(os.path.join(CONTRACTS, path), encoding="utf-8") as file: return json.load(file)


def brains_own():
    """the Kinds that no Package may bring"""
    return set(of_contract("api/kinds.json")["kinds"])


@functools.cache
def form(contract, name):
    return jsonschema.Draft202012Validator({"$defs": of_contract("%s/%s.schema.json" % (contract, contract))["$defs"], "$ref": "#/$defs/" + name})


def refuse_misfit(contract, name, value, whose):
    """refuses what is not of this form. `whose`: the word or the page it was made of, for where the mistake is"""
    wrong = min(form(contract, name).iter_errors(value), key=lambda one: list(map(str, one.absolute_path)), default=None)
    if wrong: whose.refuse("%s: %s" % ("/".join(map(str, wrong.absolute_path)) or "it", re.sub(r" do(es)? not match any of the regexes.*", " is nothing it knows", wrong.message)[:200]))
