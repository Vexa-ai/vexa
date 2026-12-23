"""a write rule a release declares and its installed version did not widens who may write: a stop that only the operator's own
words lift, never the install wrapper's autonomous ones (pkg/hot.py widens, accept_words; core/sql/78-write-rule-declared.sql)"""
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

    def test_autonomous_words_never_lift_it(self):
        stops = [hot.WIDENS + ROW]
        line = {"package": "Connections"}
        sha = hot.stops_sha256(stops)
        self.assertEqual(hot.accept_words(stops, {sha}, line, words_at="autonomous:")[0], hot.WIDENS_AUTO)
        line = {"package": "Connections"}
        self.assertEqual(hot.accept_words(stops, {sha}, line, words_at="session X, 2026-12-16T18:00Z"), [])


if __name__ == "__main__":
    unittest.main()
