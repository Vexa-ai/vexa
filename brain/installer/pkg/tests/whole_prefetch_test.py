"""Full reads retain key order, all pages, caller, planned records and replay fingerprints."""
import threading
from unittest.mock import patch
from where import OPEN
from pkg import wire

search, fetching = threading.Event(), threading.Event()
main = threading.get_ident()


class Client:
    def fork(self):
        return Client()

    def call(self, tool, args):
        assert tool == "find" and threading.get_ident() != main
        search.set()
        assert fetching.wait(3)
        if "cursor" not in args:
            return {"results": [{"id": "p"}], "cursor": "page2"}
        return {"results": [{"id": "q"}]}


def records(client, ids):
    assert threading.get_ident() == main
    if ids:
        fetching.set()
        assert search.wait(3)
    return [{"id": i, "rev": 1, "body": "{}"} for i in ids]


def brain():
    b = wire.LiveBrain(Client(), caller="11111111-1111-4111-8111-111111111111")
    b.records["p"] = {"id": "p", "rev": "planned"}
    return b


with patch.object(wire, "thin_records", records):
    b = brain()
    b.prefetch_whole(["x"], ["T", "T"])
    assert b.log["kinds"]["T"] == ["p", "q"]
    assert b.kinds["T"][0]["rev"] == "planned"
    previous = brain()
    previous.prefetch(["x"])
    previous.of_kind_all(["T"])
    assert (b.log, b.records, b.kinds) == (previous.log, previous.records, previous.kinds)
    with patch.object(wire, "kind_ids", side_effect=wire.Refused("incomplete")):
        try:
            b.prefetch_whole([], ["U"])
        except wire.Refused:
            assert "U" not in b.kinds
        else:
            raise AssertionError("failed find must stop the plan")
