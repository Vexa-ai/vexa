"""Accepted terms: the first time stays, a version is a short name, and no other route writes them."""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from vexa_identity.accounts import terms
from vexa_identity.accounts.users import UserAdminPatch

NOW = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)


def test_the_first_time_stays_and_the_other_data_too():
    once = terms.with_accepted({"diagnostics": {"x": 1}}, "v1", NOW)
    assert once == {"diagnostics": {"x": 1}, "terms_accepted": {"v1": "2027-01-15T12:00:00+00:00"}}
    assert terms.with_accepted(once, "v1", NOW + timedelta(days=9)) == once
    twice = terms.with_accepted(once, "v2", NOW + timedelta(days=9))
    assert terms.accepted_at(twice, "v1") == "2027-01-15T12:00:00+00:00" and terms.accepted_at(twice, "v2")


@pytest.mark.parametrize("data", (None, {}, [], {"terms_accepted": None}, {"terms_accepted": ["v1"]},
                                  {"terms_accepted": {"v1": ""}}, {"terms_accepted": {"v1": True}}))
def test_what_is_no_record_is_no_acceptance(data):
    assert terms.accepted_at(data, "v1") is None


def test_an_accounts_row_does_not_grow_without_end():
    full = {"terms_accepted": {f"v{n}": "t" for n in range(terms.MOST_VERSIONS)}}
    assert terms.with_accepted(full, "v1", NOW) == full
    with pytest.raises(terms.TooManyVersions):
        terms.with_accepted(full, "one-more", NOW)


@pytest.mark.parametrize("body", ({"version": ""}, {"version": "a b"}, {"version": "v" * 41}, {"version": "v1\n"},
                                  {"version": "v1", "at": "2020-01-01"}, {}))
def test_a_body_with_no_version_or_with_a_time_of_its_own_is_refused(body):
    with pytest.raises(ValidationError):
        terms.TermsAccepted(**body)


def test_the_operators_patch_of_an_account_cannot_write_them():
    with pytest.raises(ValidationError):
        UserAdminPatch(data={"terms_accepted": {"v1": "2020-01-01"}})
