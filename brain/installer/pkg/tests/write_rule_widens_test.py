"""a write rule a release declares and its installed version did not widens who may write: the installer names it as a stop and notes
it on the package's fact (pkg/hot.py widens, accept_words); the core lets it land only after its own yes (core/sql/78-write-rule-declared.sql)"""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from pkg import hot

ROW = "write.rule:open:add:see:connections:KeyConnection"


class B:
    def __init__(self, declares=None): self.declares = declares
    def read(self, key):
        return None if self.declares is None else {"body": json.dumps({"kind": "Installed", "declares": self.declares})}


def plan(*keys):
    return {"report": {"package": "Connections", "version": "2.0.0"},
            "ops": [{"op": "node", "body": json.dumps({"kind": "GlobalDeclaration", "key": k, "value": True})} for k in keys]}


class Widens(unittest.TestCase):
    def test_new_row_stops(self):
        self.assertEqual(hot.widens(plan(ROW), B({})), [hot.WIDENS + ROW])
        self.assertEqual(hot.widens(plan(ROW), B(None)), [hot.WIDENS + ROW])

    def test_kept_row_or_other_key_does_not(self):
        self.assertEqual(hot.widens(plan(ROW, "sensor:x"), B({ROW: True})), [])

    def test_it_is_noted_with_its_hash_and_nothing_stops(self):
        """the installer asks no confirmation: it writes the stop down, and the core refuses the landing until its own yes names the key"""
        stops, line, noted = [hot.WIDENS + ROW], {"package": "Connections"}, {}
        self.assertEqual(hot.accept_words(stops, set(), line, noted, words_at="autonomous:"), [])
        self.assertEqual((line["stops"], line["stops_accepted"]), (stops, hot.stops_sha256(stops)))
        self.assertEqual((noted["stops_accepted"]["stops"], noted["stops_accepted"]["words"]), (stops, "autonomous:"))


if __name__ == "__main__":
    unittest.main()
