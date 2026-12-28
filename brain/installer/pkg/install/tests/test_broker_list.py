"""An automation or a mapping on the broker's list is written only with the sum the list holds."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.install import broker_list                                     # noqa: E402
from pkg.read import Refused                                            # noqa: E402
from pkg.release import ids                                             # noqa: E402
from pkg.send import Change                                             # noqa: E402

INSTALLER = "00000000-0000-4000-8000-0000000000aa"
AUTOMATION = {"kind": "Automation", "name": "Read", "steps": [{"action": "request", "connection": "example", "call": "get"}]}
MAPPING = {"kind": "Mapping", "name": "Items"}


def own(key):
    return ids.key_id(INSTALLER, key)


class BrokerList(unittest.TestCase):
    def listed(self, automation_sum):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        path = os.path.join(holder.name, "connection_pins.v1.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"installer": INSTALLER, "connections": {"example": {"service": {"callers": {own("automation:notes/read"): {
                "sha256": automation_sum, "mapping": own("mapping:notes/items"), "mapping_sha256": broker_list.digest(MAPPING)}}}}}}, f)
        return mock.patch.dict(os.environ, VEXA_CONNECTIONS_PINS_FILE=path)

    def changes(self):
        return [Change("Notes", "1.0.0", ({"key": "automation:notes/read", "body": AUTOMATION},
                                          {"key": "mapping:notes/items", "body": MAPPING}))]

    def test_the_sums_the_list_holds_pass(self):
        with self.listed(broker_list.digest(AUTOMATION)):
            broker_list.refuse_off_the_broker_list(self.changes())

    def test_another_sum_stops_the_install_naming_each_one_off_the_list(self):
        with self.listed("0" * 64), self.assertRaisesRegex(Refused, "broker's list must hold the new sums first:\n  Notes: the automation "
                                                                    "calling example automation:notes/read$"):
            broker_list.refuse_off_the_broker_list(self.changes())

    def test_no_list_beside_the_installer_checks_nothing(self):
        with mock.patch.object(broker_list, "list_path", lambda: None):
            broker_list.refuse_off_the_broker_list(self.changes())


if __name__ == "__main__":
    unittest.main()
