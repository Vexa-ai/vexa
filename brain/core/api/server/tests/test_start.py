"""A wrong setting stops the start, and its value is said nowhere. The API never runs with what only the machine may have."""

import unittest
from unittest import mock

from core.api.server import start

GOOD = {"BRAIN_DSN": "postgresql://made-up", "BRAIN_LISTEN_ON": "0.0.0.0", "BRAIN_ENCRYPTING_KEY": "/keys/one", "BRAIN_SIGNING_KEY": "/keys/two",
        "BRAIN_MACHINE_PUBKEY": "/keys/three", "PANEL_ORIGIN": "https://main.example"}


class Start(unittest.TestCase):
    def refused(self, name, value):
        with self.assertRaises(SystemExit) as said: start._refuse_what_does_not_go_together(start.settings_from({**GOOD, name: value}))
        self.assertIn(name, str(said.exception))
        if value: self.assertNotIn(value, str(said.exception))

    def test_what_is_missing_or_wrong(self):
        start._refuse_what_does_not_go_together(start.settings_from(GOOD))
        for name in GOOD:
            with self.subTest(name): self.refused(name, "")
        for name, value in (("PANEL_ORIGIN", "http://main.example"), ("PANEL_ORIGIN", "https://main.example/a"), ("BRAIN_POOL_MAX", "9999"),
                            ("BRAIN_LISTEN_ON", "everywhere"), ("BRAIN_BROKER", "http://broker:9")):
            with self.subTest(name): self.refused(name, value)

    def test_hosts_that_must_be_apart(self):
        self.refused("CONFIRM_ORIGIN", "https://main.example")
        self.refused("BRAIN_PAGES_HOST", "pages.main.example")
        with self.assertRaises(SystemExit): start._refuse_what_does_not_go_together(start.settings_from(
            {**GOOD, "PANEL_ORIGIN": "https://main.test", "CONFIRM_ORIGIN": "https://yes.other.example", "BRAIN_PAGES_HOST": "pages.other.example"}))

    def test_a_file_that_is_no_key_names_its_setting_and_not_the_path(self):
        with self.assertRaises(SystemExit) as said: start.keys_from(start.settings_from({**GOOD, "BRAIN_ENCRYPTING_KEY": "/not/there"}))
        self.assertEqual(str(said.exception), "BRAIN_ENCRYPTING_KEY: this file is not there or is not a key")

    def test_not_with_the_machines_own_key(self):
        for name in start.NOT_HERE:
            with self.subTest(name), mock.patch.dict(start.os.environ, {**GOOD, name: "made-up"}, clear=True), self.assertRaises(SystemExit) as said: start.main()
            self.assertIn(name, str(said.exception))


if __name__ == "__main__": unittest.main()
