"""Whoever has a key is not told that they have none, and whoever can do nothing about it hears who can."""

import unittest
from unittest import mock

from core.api.request.refusal import Refusal
from core.api.tools import payer

TERMS = {"agreed": "agreed", "terms": 1, "name": "made-up.model", "most_cents": "made-up.most"}
WORK = {"model": {"for_automations": {"kind": "MadeUpChoice", **{name: name for name in (*payer.A_MODEL, "most_cents")}, "brain_pays": TERMS}}}


class Payer(unittest.TestCase):
    def test_a_silent_broker_is_not_a_missing_key(self):
        for more, why in (({"agreed": {"what_for": ["chat"]}}, "choose"), ({"unread": True}, "unread"), ({}, "off")):
            with self.subTest(why), mock.patch.object(payer.job_form, "declared", lambda: []), mock.patch.object(payer, "paying", lambda: None), \
                    mock.patch.object(payer, "connections", lambda caller, agreed, more=more: [{"title": "A calendar"}, {"title": "A model", **more}]):
                self.assertEqual(payer.who_pays(None)["why"], why)

    def test_a_model_of_the_brain_that_is_offered_no_more_is_not_the_fault_of_who_asks(self):
        """Boris agreed that the Brain pays. He chose nothing and can choose nothing: a Keeper can."""
        put = lambda name, *does: self.enterContext(mock.patch.object(payer, name, *does))
        put("_said_by_hand", lambda caller, kind: {"agreed": 1})
        put("paying", lambda: {"connection": "of-the-brain", "provider": "A provider", "full_until": None})
        put("connections", lambda caller, agreed: [])
        put("may", lambda *what: False)
        self.enterContext(mock.patch.object(payer.job_form, "declared", lambda: [WORK]))
        self.enterContext(mock.patch.object(payer.settings, "value_of", lambda key: [{"id": "a-newer-model"}]))
        for set_, why, lacks in (({"made-up.model": "an-older-model", "made-up.most": 50}, "not_set", "no model that is still offered"), ({"made-up.model": "a-newer-model"}, "not_set", "no limit"),
                                 ({"made-up.model": "a-newer-model", "made-up.most": 50}, None, None)):
            written, press = mock.Mock(**{"asked.return_value": mock.Mock(body={})}), mock.Mock(by_grant=None)
            with self.subTest(set_), mock.patch.object(payer.settings, "values", lambda fresh, set_=set_: set_):
                self.assertEqual(payer.who_pays(None).get("why"), why)
                if not lacks: self.assertEqual(payer.model_for(written, WORK, press)[1], 50); continue
                with self.assertRaises(Refusal) as no: payer.model_for(written, WORK, press)
                self.assertIn(lacks, no.exception.say)
                self.assertIn("A Keeper of the Brain", no.exception.say)


if __name__ == "__main__": unittest.main()
