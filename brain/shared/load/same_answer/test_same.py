"""What can be known without a brain: the comparison sees what it must see and no more.

    python3 test_same.py
"""
import datetime

import questions
import same
from world import PEOPLE, key_id

NOW = datetime.datetime(2026, 5, 1, 12, tzinfo=datetime.timezone.utc)
A, B = PEOPLE["ann"], PEOPLE["bob"]


def test_what_may_differ_is_taken_out():
    first = same.plain({"id": A, "at": "2026-05-01T11:59:00.5+00:00", "cursor": "c2." + "a" * 40, "seq": 7}, {A: "@ann"}, NOW)
    assert first == {"id": "@ann", "at": "<now>", "cursor": "<place>", "seq": "<count>"}


def test_what_may_not_differ_stays():
    kept = {"due": "2026-02-03T10:00:00Z", "rank": 3, "rev": 2, "can_change": True, "body": "text"}
    assert same.plain(kept, {}, NOW) == kept


def test_sorts():
    row = lambda *ids: {"results": [{"id": i} for i in ids]}
    assert same.sort_of((200, row(A)), (200, row(A, B))) == "access"
    assert same.sort_of((200, row(A, B)), (200, row(B, A))) == "answer"
    assert same.sort_of((404, {"error": "x"}), (200, {})) == "access"
    assert same.sort_of((404, {"error": "x"}), (403, {"error": "x"})) == "access"
    assert same.sort_of((400, {"error": "x"}), (400, {"error": "y"})) == "words"
    assert same.sort_of((400, {"error": "x", "reason": "a"}), (400, {"error": "x", "reason": "b"})) == "answer"


def test_another_order_is_named():
    a, b = {"kind": 2}, {"kind": 3}
    assert same.where({"facts": [a, b]}, {"facts": [b, a]}) == "/facts: the same 2 items in another order"
    assert same.where({"facts": [a, b]}, {"facts": [b, b]}) == "/facts/0/kind: 2 | 3"


def test_nothing_is_lost():
    old, new = {"a": (200, 1), "b": (200, [1, 2])}, {"b": (200, [1, 3]), "c": (200, 1)}
    assert {(sort, name) for sort, name, _ in same.differences(old, new)} == {("answer", "a"), ("answer", "b"), ("answer", "c")}
    assert same.differences(old, old) == []


def test_ids_are_the_core_s_own():
    # the example of the Core's derivation: uuid version 8, the same for the same person and key
    assert key_id(A, "k") == key_id(A, "k") != key_id(B, "k") and key_id(A, "k")[14] == "8"


def test_questions_have_names_of_their_own():
    names = [name for name, _ in questions.reads()]
    assert len(names) == len(set(names))
    assert "/v1/find?kind=Task&in={library}" in dict(questions.reads()).values()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok   ", name)
