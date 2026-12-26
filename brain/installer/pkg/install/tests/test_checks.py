"""What the installer judges beside what is in force. Runs on the packages in pkg/tests/full, against doubles/releases.py."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from doubles.releases import StandInBrain                               # noqa: E402
from pkg import install, read, send                                     # noqa: E402
from pkg.install import checks                                          # noqa: E402

FULL = os.path.join(os.path.dirname(__file__), "..", "..", "tests", "full")


def steps(count, **more):
    return {"automations/a.json": json.dumps({"kind": "Automation", "name": "a", "steps": [{}] * count, "on_fail": [], **more})}


class Checks(unittest.TestCase):
    def test_every_package_of_the_folder_goes_in_at_once_and_a_second_time_changes_nothing(self):
        brain, names = StandInBrain(), sorted(read.folders(FULL))
        for expected in (True, False):
            changes = install.changes_for("install", names, brain, [FULL])
            answer = send.look(brain, changes)
            self.assertEqual(answer.in_the_way, ())
            self.assertEqual(bool(answer.changes), expected)
            send.write(brain, changes, answer.digest)

    def test_an_automation_the_worker_would_not_load_is_refused(self):
        limits = {"values": {name: 2 for name in read.core_automations().RAISE.values()}}
        checks.refuse_over_limits(limits, steps(2))
        with self.assertRaisesRegex(read.Refused, "the worker would refuse: a "):
            checks.refuse_over_limits(limits, steps(3))
        checks.refuse_over_limits({}, steps(300))

    def test_an_automations_needs_raise_a_limit_up_to_its_ceiling_only(self):
        limits = {"values": {"automation_steps": 10, "automation_on_fail": 3}, "ceilings": {"automation_steps": 14}}
        for why, held, parts in (
                (None, limits, steps(10)),
                (None, limits, steps(12, needs={"automation_steps": 12})),
                ("12 steps, more than automation_steps 10", limits, steps(12)),
                ("4 on_fail, more than automation_on_fail 3", limits, steps(5, on_fail=[{}] * 4)),
                ("needs.automation_steps 16 is above what the Limits record allows .14.", limits, steps(12, needs={"automation_steps": 16})),
                (".no raise.", dict(limits, ceilings={}), steps(12, needs={"automation_steps": 12})),
                (".no raise.", limits, steps(1, needs={"automation_on_fail": 5})),
                ("needs.nonsense is not a name of the Limits record", limits, steps(1, needs={"nonsense": 1}))):
            with self.subTest(why):
                if why is None:
                    checks.refuse_over_limits(held, parts)
                    continue
                with self.assertRaisesRegex(read.Refused, why):
                    checks.refuse_over_limits(held, parts)

    def test_two_providers_of_the_catalog_are_refused(self):
        class Two:
            def every(self, kind, here=False):
                return [{"package": name, "provides": ["view.catalog"]} for name in ("Shell", "Other")]
        with self.assertRaisesRegex(read.Refused, "Other and Shell"):
            checks.provider_of(Two(), None)

    def test_a_column_two_packages_add_is_refused(self):
        def release(package, *columns):
            body = {"kind": checks.KIND, "package": package, "slot": "columns", "on": "type:Person", "part": {"joined": {"columns": [{"key": c} for c in columns]}}}
            return package.lower(), {"release.json": json.dumps({"package": package}), "contributions/a.json": json.dumps(body),
                                     "contributions/a.json.seed.json": json.dumps({"key": "contribution:" + package, "order": 1})}
        brain = StandInBrain()
        checks.refuse_crowding(brain, [release("One", "a"), release("Two", "b")])
        with self.assertRaisesRegex(read.Refused, "each is there once"):
            checks.refuse_crowding(brain, [release("One", "a"), release("Two", "a")])


if __name__ == "__main__":
    unittest.main()
