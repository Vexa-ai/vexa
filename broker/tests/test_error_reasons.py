"""Every refusal and fault carries a typed `reason` beside its sentence (credential-broker.v1 Error).

agent-api and the agent must tell an outage of this deployment from an authorization the person can
renew: `store_unavailable` (reconnecting cannot help), `reconnect_required` (it can), and
`provider_error` (it cannot). A reconnect sentence that is not listed in `reasons.RECONNECT` would
be answered `provider_error`, so every one this package raises is checked against the list.
"""
import re
from pathlib import Path
from unittest.mock import patch

from conftest import OWNER

import pytest
from fastapi import HTTPException

from vexa_broker.google import providers
from vexa_broker.door import refusals as reasons
from vexa_broker.outside.faults import UpstreamFault

SRC = Path(__file__).resolve().parents[1] / "vexa_broker"


def test_every_reconnect_sentence_is_listed():
    from vexa_broker.door import refusals as reasons
    from vexa_broker.own_caller import refusals as own

    raised = set()
    for f in SRC.rglob("*.py"):
        for sentence in re.findall(r'"([^"\n]*reconnect[^"\n]*)"|\'([^\'\n]*reconnect[^\'\n]*)\'', f.read_text()):
            text = next(s for s in sentence if s)
            if text[0].isupper() and ";" in text:
                raised.add(text)
    listed = reasons.RECONNECT | own.RECONNECT
    assert raised and raised <= listed, raised - listed
    # and nothing listed that no code raises; a custom service's sentences are raised by its own folder alone
    assert listed <= raised, listed - raised
    assert not reasons.RECONNECT & own.RECONNECT
    for f in SRC.rglob("*.py"):
        if "own_caller" not in f.parts:
            assert not any(f'"{s}"' in f.read_text() for s in own.RECONNECT), f


def _calendar(connection, ready, store, **value):
    cid = connection("acme_cal")
    store.put(cid, {"owner": OWNER, "value": {"access_token": "t", "refresh_token": "", "expires_at": 0,
                                               "scope": "", **value}})
    ready(cid)
    return cid


def _who():
    return {"actor": OWNER, "session": "s", "role": "human"}


def test_an_expired_authorization_is_reconnect_required(connection, ready, store, broker):
    # the account-read route these once went through is gone; the refresh is the
    # broker's own (`Broker.refreshed`, the calendar sensor's path)
    cid = _calendar(connection, ready, store)
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    value = broker.must_get(cid, row["version"], owner=OWNER)["value"]
    with pytest.raises(providers.ProviderError) as e:
        broker.refreshed(_who(), cid, row, value, "op")
    assert reasons.refusal_reason(str(e.value)) == "reconnect_required"


def test_a_store_that_does_not_answer_is_store_unavailable(connection, ready, store, broker):
    cid = _calendar(connection, ready, store)
    store.fail = "config"
    with pytest.raises(HTTPException) as e:
        broker.must_get(cid, 1, owner=OWNER)
    assert e.value.status_code == 503 and e.value.reason == "store_unavailable"


def test_a_provider_outage_is_provider_error(connection, ready, store, broker):
    cid = _calendar(connection, ready, store, refresh_token="r")
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    value = broker.must_get(cid, row["version"], owner=OWNER)["value"]
    with patch.object(providers, "refresh", side_effect=UpstreamFault("provider", "unreachable", "down")):
        with pytest.raises(UpstreamFault) as e:
            broker.refreshed(_who(), cid, row, value, "op")
    assert e.value.status == 503
