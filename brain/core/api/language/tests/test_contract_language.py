"""The examples of the contract, on the code that keeps it. What a search answers to the same conditions is tried in core/sql/reading."""

import json
import unittest

from core.api.language.automation import check_automation, over_settings
from core.api.language.condition import SEARCHED, check_condition, holds
from core.api.language.functions.time import moment
from core.api.language.mapping import check_mapping
from core.api.language.tool import check_tool
from core.api.language.value import NOTHING, value_of
from shared.contracts import examples

CHECKS = {"Automation": check_automation, "Tool": check_tool, "Mapping": check_mapping}


def so_far(said): return {**said, "now": moment(said.get("now"))}


def value(asks):
    got = value_of(asks["value"], so_far(asks["so_far"]))
    return {"nothing": True} if got is NOTHING else {"gives": got}


def body(asks):
    more = {"required_of": lambda kind: asks["required"].get(kind, ())} if "required" in asks else {}       # what the Kinds of a Tool require
    wrong = CHECKS[asks["body"]["kind"]](asks["body"], **more)
    return not wrong and not ("settings" in asks and over_settings(asks["body"], asks["settings"]))


class TheContract(unittest.TestCase):
    def test_a_value_gives_what_the_contract_says(self):
        examples.run("language", "core/api/language", value, "worked_out")

    def test_a_condition_holds_as_the_contract_says(self):
        examples.run("language", "core/api/language", lambda asks: holds(asks["condition"], so_far(asks["so_far"])), "asked")

    def test_a_search_takes_what_the_contract_says(self):
        examples.run("language", "core/api/language", lambda asks: not check_condition(asks["condition"], search=True), "searched")

    def test_a_search_knows_the_operations_the_contract_names(self):
        self.assertEqual(sorted(SEARCHED), sorted(json.loads((examples.HERE / "language" / "condition.schema.json").read_text(encoding="utf-8"))["$defs"]["of_a_search"]["enum"]))

    def test_a_form_is_taken_or_refused(self):
        for form, check in (("condition", check_condition), ("automation", check_automation), ("tool", check_tool), ("mapping", check_mapping)):
            with self.subTest(form): examples.run("language", "core/api/language", lambda said, check=check: not check(said), form)

    def test_a_whole_body_that_could_not_work_is_refused(self):
        examples.run("language", "core/api/language", body, "checked")


if __name__ == "__main__": unittest.main()
