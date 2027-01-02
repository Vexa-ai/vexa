"""The contract broker, the side the Broker asks: its own words, in and out, over doors that know only the names of now."""

import json
import unittest
from unittest import mock

from core.api.request.refusal import Refusal
from core.api.server import broker_today
from core.api.server.tests.stand_in import Server, key_of
from shared.contracts import examples

OF_THE_HOSTS = "99999999-9999-4999-8999-999999999999"
CONNECTION_OF = {"broker": "example-feed", "held": "44444444-4444-4444-8444-444444444444"}       # what the Grant names, by the source of what is said of it


class ContractBroker(Server):
    def setUp(self):
        super().setUp()
        self.token, base = key_of("broker", "Anna"), mock.MagicMock()
        base.__enter__.return_value.execute = self.rows
        self.enterContext(mock.patch.object(broker_today, "as_caller", lambda caller: base))
        self.enterContext(mock.patch.object(broker_today.ready, "ready", lambda: {"ok": True}))
        self.enterContext(mock.patch.object(broker_today.settings, "value_of", lambda key: self.answers["body"]["limits"][key]))
        for module, name, does in ((broker_today, "get_node", self.get_node), (broker_today, "write", self.write),
                                   (broker_today.events, "came", self.came), (broker_today.in_force, "declared", self.declared)):
            self.enterContext(mock.patch.object(module, name, autospec=True, side_effect=does))      # asked in another form than it has, it stops the test

    def get_node(self, caller, id, wants=None):
        if self.asks["method"] == "POST": return {"id": id, "kind": "Grant", "body": {"connection": CONNECTION_OF[self.asks["body"]["source"].partition(":")[0]]}}
        if self.answers["status"] == 404 or id == OF_THE_HOSTS: raise Refusal(404, "not_found")
        said, body = self.answers["body"], json.loads(self.answers["body"]["body"])
        return {**{name: said[name] for name in ("id", "by", "at", "rev", "facts")}, "kind": body["kind"], "body": body, "trusted": said["vouched"]}

    def rows(self, sql, values=()):
        if "core_has" in sql: return [(self.answers["status"] == 200, self.answers["body"].get("may"))]
        if "core_connections" in sql: return [(one["id"],) for one in self.answers["body"]["results"]]
        return [(OF_THE_HOSTS,)]

    def write(self, *asked, **how): return {"results": [self.answers["body"]]}

    def came(self, event):
        if self.answers["status"] == 409: raise Refusal(409, self.answers["body"]["reason"], self.answers["body"]["error"])
        return self.answers["body"]

    def declared(self): return {"meeting.hosts": ["meet.example"]} if self.answers["status"] == 200 else {}

    def test_what_the_broker_asks(self):
        """Two examples ask the same and hear another answer, so what is behind the doors goes by the order of the examples."""
        behind = iter([one.value["answers"] for one in examples.of("broker", "asked_of_the_brain") if one.taken])

        def take(asks):
            self.asks, self.answers = asks, next(behind)
            status, said = self.ask(asks["method"], asks["path"], asks.get("body"))
            return {"status": status, "body": said}
        examples.run("broker", "core/api/server", take, "asked_of_the_brain")


if __name__ == "__main__": unittest.main()
