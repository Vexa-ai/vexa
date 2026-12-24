"""The one language contract (shared/contracts/language.v2): its condition cases, answered by the evaluator the worker uses and judged by the
check a search runs. That schemas, examples and checkers agree is shared/checks/gates/contractgoldens; that the database gives the same
answers is core/tests/56_predicate.py."""

import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, ROOT)

from core.api.language import compare
from core.api.language import when
from core.api.request import errors
from core.api.server import wiring
from core.api.tools import input_keys
from core.tests import client

wiring.wire()
C = client.Checks()
CASES = json.load(open(os.path.join(ROOT, "shared", "contracts", "language.v2", "examples", "condition-cases.json"), encoding="utf-8"))["cases"]


def refuse(word): raise ValueError(word)


def searched(text):
    """does a search take this condition, read from its text as the search route reads it?"""
    try: where = json.loads(text, parse_constant=refuse, parse_float=compare.exact_number, parse_int=compare.exact_number)
    except (ValueError, errors.Fail): return False
    return when.check_where(where) is None


met, asked = [c for c in CASES if "given" in c], [c for c in CASES if "text" in c]
wrong = [c for c in met if when.holds(c["when"], c["given"], clock=lambda c=c: c["clock"]) is not c["holds"]]
C.add("every case is met, or not, as it says", met and not wrong, wrong[:2])
wrong = [c for c in met if when.check_where(c["when"]) is not None and set(c["given"]) == {"record"}]
C.add("a search takes the conditions that read a record", not wrong, wrong[:2])
wrong = [c for c in asked if searched(c["text"]) is not c["is_valid"]]
C.add("a search takes a condition, or refuses it, as its case says", asked and not wrong, wrong[:2])
C.add("both kinds make up the file", len(met) + len(asked) == len(CASES), len(CASES))
C.add("the path a key of inputs may read is the contract's", input_keys.INPUT_KEY_PATH.fullmatch("a.b") and not input_keys.INPUT_KEY_PATH.fullmatch("a..b"))
C.done("language contract")
