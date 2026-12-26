"""A kept field's path: dotted segments of letters, digits and _, each segment allowed one leading $ (a service's own field, as
PostHog's $host), the same grammar in the broker (connections._KPATH) and in broker.v1's schema (#/$defs/path), which pkg build
checks. Lengths and depth stay as they were; no other character is allowed."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from vexa_broker.connections import catalog as cx
from vexa_broker.calls.declared_call import keep

SCHEMA = Path(__file__).resolve().parents[2] / "brain" / "shared" / "contracts" / "broker.v1" / "broker.schema.json"

FEED = {
    "kind": "Connection", "name": "example-feed", "host": "api.example.test", "auth": "service",
    "calls": {"events.list": {"method": "GET", "path": "/events", "args": ["after"], "money": False,
                              "keep": ["next", "results.id"]}},
}

ACCEPT = ["results.properties.$host", "$host", "results.$x.y", "a", "a.b_c.D9", "$" + "a" * 64, ".".join(["$a"] * 16)]
REFUSE = ["$$x", "a$b", "$", ".$x", "a.$", "a.$$b", "a$", "a..b", "a.", "$a.", "a-b", "a b", "a/b", "a[0]",
          "a" * 65, "$" + "a" * 65, ".".join(["a"] * 17), ".".join(["$a"] * 17), ""]


def _with_keep(paths):
    body = copy.deepcopy(FEED)
    body["calls"]["events.list"]["keep"] = list(paths)
    return body


@pytest.mark.parametrize("path", ACCEPT)
def test_a_kept_path_with_one_leading_dollar_a_segment_is_declared(path):
    assert cx.fits(_with_keep(["next", path])) == ""


@pytest.mark.parametrize("path", REFUSE)
def test_a_kept_path_outside_the_grammar_is_refused(path):
    assert cx.fits(_with_keep(["next", path])) != ""


def test_the_broker_and_the_contract_hold_the_same_grammar():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    pattern = schema["$defs"]["path"]["pattern"]
    assert pattern == "^" + cx._KPATH.pattern + "$"
    for path in ACCEPT + REFUSE:
        assert bool(re.search(pattern, path)) == bool(cx._KPATH.fullmatch(path)), path


def test_only_the_dollar_fields_named_are_kept():
    answer = {"next": "n", "results": [{"id": "e1", "properties": {"$host": "vexa.ai", "$pathname": "/pricing", "$browser": "Chrome",
                                                                    "other": "x"}}]}
    got = keep(answer, ["next", "results.id", "results.properties.$host", "results.properties.$pathname"])
    assert got == {"next": "n", "results": [{"id": "e1", "properties": {"$host": "vexa.ai", "$pathname": "/pricing"}}]}
