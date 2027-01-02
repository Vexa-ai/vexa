"""The contract api, the side that answers: which address, who may come, what its door is handed, and in which form the answer goes out.

What the doors of the other folders give is taken from the contract itself: each folder tries its own. But a door is asked in the form it really has, so a name
that it does not take stops the test here."""

import inspect
import unittest
from unittest import mock

from core.api.changes import since
from core.api.connections import disconnect, events, model
from core.api.connections import list as connection_list
from core.api.erase import ask as erase_ask
from core.api.guests import answers, maker, who
from core.api.nodes import bytes as files
from core.api.nodes import count, end_account, find, offered, read, rights, settings, walk, whoami, write
from core.api.request.refusal import Refusal
from core.api.runs import seen
from core.api.server import ready
from core.api.server.tests.stand_in import Server, key_of, login_of
from core.api.signin import credentials
from core.api.signin.program import tokens
from core.api.tools import call, payer, site
from shared.contracts import examples

DOORS = ((whoami, "who_am_i"), (read, "get_node"), (read, "get_nodes"), (read, "get_node_by_name"), (read, "get_text_at"), (write, "write"), (find, "find"), (walk, "walk"), (find, "people"), (offered, "waiting"), (rights, "rights_given"),
         (count, "tally"), (count, "by_ladder"), (since, "changes_since"), (files, "put_bytes"), (settings, "get_settings"), (settings, "set_setting"),
         (seen, "runs_of"), (seen, "stopped"), (seen, "again"), (call, "call_tool"), (payer, "who_pays"), (site, "read_site"), (model, "ask_model"), (events, "came"), (connection_list, "connections"),
         (disconnect, "disconnect"),
         (credentials, "ways_in"), (credentials, "may_add"), (credentials, "end_signin"), (tokens, "programs_of"), (tokens, "works_in"), (erase_ask, "state"), (erase_ask, "ask"),
         (erase_ask, "take_back"), (end_account, "who_could_keep"), (end_account, "end"),
         (answers, "page"), (answers, "ask"), (answers, "about"), (answers, "wait"), (maker, "brings"), (who, "key_of"))
OF_THE_SERVER = {"sign_in", "not_here", "not_this_way"}       # the server itself says these, before any door is asked


class ContractApi(Server):
    def setUp(self):
        super().setUp()
        for module, name in DOORS: self.enterContext(mock.patch.object(module, name, self.door(getattr(module, name))))
        for name, value in (("THIS_STEP", 1), ("listen", lambda: {"on": True, "heard": 0.1}), ("FORM_KEPT", mock.Mock(get=lambda key: None))):
            self.enterContext(mock.patch.object(ready, name, value))
        for name, value in (("value_of", lambda key: 1000), ("_next", lambda caller: None), ("_sees", lambda caller: True), ("_key", lambda purpose: None),
                            ("decrypt", lambda text, key: text and {"link": "a-link"}), ("encrypt", lambda what, key, until: "made-up")):
            self.enterContext(mock.patch.object(who, name, value))      # nobody has a cookie, and every key of a link opens
        self.database.told.update(core_packages_at=[], core_declarations=[])        # no Kind is work: of no Node it is said why nobody takes it
        self.database.told["core_form"] = [{"name": "groups", "step": 1, "oldest_api": 1}]

    def door(self, real):
        form = inspect.signature(real)

        def stands_in(*given, **named):
            form.bind(*given, **named)
            answers = examples.answer("api", self.asks)
            if answers["status"] < 400: return _known(answers["body"])
            more = dict(answers["body"])
            why, _ = more.pop("reason"), more.pop("error")
            self.assertNotIn(why, OF_THE_SERVER, "a door was asked by somebody who may not come")
            raise Refusal(answers["status"], why, **more)
        return stands_in

    def take(self, asks):
        self.asks, who = asks, asks["who"]
        self.login = login_of(asks["as"], again=who == "browser again", by_code=who == "browser by code") if who.startswith("browser") else None
        self.token = key_of(who, asks.get("as")) if who != "nobody" and not self.login else None
        status, said = self.ask(asks["method"], asks["path"], asks.get("body"), {"origin": "https://main.example"} if self.login else None)      # a browser says whose page asks
        return {"status": status, "body": said}

    def test_the_exchanges(self): examples.run("api", "core/api/server", self.take, "exchange")


def _known(body):
    """A door never gives `"?"` for what one operation did."""
    return {**body, "results": [{} if one == examples.ANY else one for one in body["results"]]} if isinstance(body, dict) and "results" in body else body


if __name__ == "__main__": unittest.main()
