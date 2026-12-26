"""The brain's Gmail Grants: two mailboxes, reader and drafter, exact scope.

Pure checks; no network, no real address (test addresses are example.test)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from vexa_broker.google import brain_gmail as g
from vexa_broker.google.provider_base import DRAFT_SCOPE, READ_SCOPE

PERSON = "11111111-1111-4111-8111-111111111111"
READER = "22222222-2222-4222-8222-222222222222"
DRAFTER = "33333333-3333-4333-8333-333333333333"
GRANT = "44444444-4444-4444-8444-444444444444"
BROKER = "55555555-5555-4555-8555-555555555555"
OTHER = "66666666-6666-4666-8666-666666666666"
NOW = datetime(2026, 11, 24, 23, 0, tzinfo=timezone.utc)
BOXES = g.mailboxes(json.dumps([
    {"connection": "gmail-info", "mailbox": "info@example.test", "collection": "support"},
    {"connection": "gmail-operator", "mailbox": "owner@example.test", "collection": "owner-mail"},
]))


def grant(calls=("gmail.history.list", "gmail.messages.get"), automation=READER, connection="gmail-info",
          by=PERSON, days=90, written=NOW - timedelta(days=1)):
    return {"id": GRANT, "by": by, "at": written.isoformat(),
            "body": {"kind": "Grant", "connection": connection, "person": PERSON, "automation": automation,
                     "expires": (written + timedelta(days=days)).isoformat(), "calls": list(calls)}}


def active(by=BROKER, state="active"):
    return [{"by": by, "body": {"kind": "grant", "state": state, "at": NOW.isoformat()}}]


def req(call="gmail.messages.get", run_as=READER, connection="gmail-info", person=PERSON, gid=GRANT):
    return {"connection": connection, "call": call, "as": person, "grant": gid, "run_as": run_as}


def check(r=None, gr=None, st=None, now=NOW):
    return g.check_grant(request=r or req(), grant=gr or grant(), states=active() if st is None else st,
                         boxes=BOXES, broker_id=BROKER, now=now)


def refused(reason, **kw):
    with pytest.raises(g.Refused) as e:
        check(**kw)
    assert e.value.reason == reason


def test_two_mailboxes_each_own_collection():
    assert BOXES["gmail-info"].collection == "support"
    assert BOXES["gmail-operator"].collection == "owner-mail"


@pytest.mark.parametrize("rows", [
    [{"connection": "gmail-a", "mailbox": "a@example.test", "collection": "c"},
     {"connection": "gmail-b", "mailbox": "A@example.test", "collection": "d"}],   # same mailbox
    [{"connection": "gmail-a", "mailbox": "a@example.test", "collection": "c"},
     {"connection": "gmail-b", "mailbox": "b@example.test", "collection": "c"}],   # shared collection
    [{"connection": "mail-a", "mailbox": "a@example.test", "collection": "c"}],    # not a gmail- name
    [{"connection": "gmail-a", "mailbox": "A <a@example.test>", "collection": "c"}],
    [{"connection": "gmail-a", "mailbox": "a@example.test", "collection": "c", "extra": 1}],
])
def test_mailbox_config_refuses_mixing_and_junk(rows):
    with pytest.raises(ValueError):
        g.mailboxes(json.dumps(rows))


def test_reader_grant_passes_and_names_its_mailbox():
    assert check() == BOXES["gmail-info"]


def test_drafter_grant_passes_on_the_owner_mailbox():
    gr = grant(calls=["gmail.drafts.create"], automation=DRAFTER, connection="gmail-operator")
    assert check(r=req("gmail.drafts.create", DRAFTER, "gmail-operator"), gr=gr).collection == "owner-mail"


def test_scope_from_calls():
    assert g.scope_for(["gmail.messages.get"]) == READ_SCOPE
    assert g.scope_for(["gmail.drafts.create"]) == DRAFT_SCOPE
    for bad, why in ((["gmail.messages.get", "gmail.drafts.create"], "grant_mixed_calls"),
                     ([], "grant_calls_required"), (None, "grant_calls_required"),
                     (["gmail.messages.send"], "grant_call_undeclared"),
                     (["gmail.messages.get", "gmail.messages.get"], "grant_calls_required")):
        with pytest.raises(g.Refused) as e:
            g.scope_for(bad)
        assert e.value.reason == why


def test_grant_without_calls_is_refused():
    gr = grant()
    del gr["body"]["calls"]
    refused("grant_calls_required", gr=gr)


def test_mixed_grant_is_refused_even_for_a_read():
    refused("grant_mixed_calls", gr=grant(calls=["gmail.messages.get", "gmail.drafts.create"]))


def test_writer_must_be_the_person():
    refused("grant_void", gr=grant(by=OTHER))


def test_run_as_must_be_the_grant_automation():
    refused("grant_run_as", r=req(run_as=DRAFTER))


def test_call_must_be_in_the_grant():
    refused("grant_call", r=req("gmail.drafts.create"))


def test_grant_for_one_mailbox_never_serves_the_other():
    refused("grant_mismatch", r=req(connection="gmail-operator"))


def test_undeclared_connection_and_call():
    refused("undeclared_connection", r=req(connection="gmail-other"))
    refused("undeclared_call", r=req(call="gmail.messages.send"))


def test_no_person_no_grant():
    refused("grant_required", r=req(person=None))
    refused("grant_mismatch", r=req(gid=OTHER))


def test_ninety_day_cap_and_expiry():
    refused("grant_expired", gr=grant(days=91))
    refused("grant_expired", now=NOW + timedelta(days=90))
    gr = grant()
    gr["body"]["expires"] = "never"
    refused("grant_expired", gr=gr)


def test_newest_state_must_be_active_by_the_broker():
    refused("grant_inactive", st=[])
    refused("grant_inactive", st=active(state="revoked"))
    refused("grant_inactive", st=active(state="expired"))
    refused("grant_inactive", st=active(by=PERSON))          # only the broker writes active
    refused("grant_inactive", st=active(state="revoked") + active())


def test_authorize_asks_exactly_one_scope_and_never_folds_earlier_grants():
    for calls, scope in ((["gmail.messages.get"], READ_SCOPE), (["gmail.drafts.create"], DRAFT_SCOPE)):
        url = g.authorize_url(calls=calls, client_id="c", redirect="https://r.example.test/cb", state="s",
                              challenge="x", mailbox=BOXES["gmail-info"])
        q = parse_qs(urlsplit(url).query)
        assert q["scope"] == [scope]
        assert "include_granted_scopes" not in q
        assert q["login_hint"] == ["info@example.test"]


def test_consent_must_equal_the_grant_scope_and_the_mailbox():
    box = BOXES["gmail-info"]
    assert g.check_consent(calls=["gmail.messages.get"], granted_scope=READ_SCOPE, account="Info@Example.test",
                           mailbox=box) == READ_SCOPE
    for scope, account, why in ((READ_SCOPE + " " + DRAFT_SCOPE, "info@example.test", "consent_scope_not_exact"),
                                (DRAFT_SCOPE, "info@example.test", "consent_scope_not_exact"),
                                ("", "info@example.test", "consent_scope_not_exact"),
                                (READ_SCOPE, "owner@example.test", "account_mismatch"),
                                (READ_SCOPE, "", "account_mismatch")):
        with pytest.raises(g.Refused) as e:
            g.check_consent(calls=["gmail.messages.get"], granted_scope=scope, account=account, mailbox=box)
        assert e.value.reason == why


def test_a_later_active_never_revives_a_revoked_or_expired_grant():
    refused("grant_inactive", st=active() + active(state="revoked"))
    refused("grant_inactive", st=active() + active(state="expired"))


def test_missing_grant_id_or_run_as_never_matches_a_missing_one():
    gr = grant()
    del gr["id"]
    refused("grant_required", r=req(gid=None), gr=gr)
    gr = grant()
    del gr["body"]["automation"]
    refused("grant_required", r=req(run_as=None), gr=gr)
    refused("grant_mismatch", gr=gr)


def test_body_person_must_match_too():
    gr = grant()
    gr["body"]["person"] = OTHER
    refused("grant_void", gr=gr)


def test_unknown_grant_fields_refused():
    gr = grant()
    gr["body"]["scope"] = "x"
    refused("grant_mismatch", gr=gr)


def test_junk_types_are_refusals_not_crashes():
    refused("grant_call_undeclared", gr=grant(calls=[["gmail.messages.get"]]))
    refused("undeclared_call", r=dict(req(), call=["gmail.messages.get"]))
    with pytest.raises(ValueError):
        check(now=NOW.replace(tzinfo=None))


def test_exactly_ninety_days_passes_and_z_suffix_parses():
    check(gr=grant(days=90))
    gr = grant()
    gr["body"]["expires"] = (NOW + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    check(gr=gr)


def test_drafter_grant_never_serves_a_read():
    gr = grant(calls=["gmail.drafts.create"], automation=DRAFTER)
    refused("grant_call", r=req("gmail.messages.get", DRAFTER), gr=gr)
