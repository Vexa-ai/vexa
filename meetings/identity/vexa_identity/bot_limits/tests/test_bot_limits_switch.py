"""The bot limit switch (VEXA_BOT_LIMITS) at admin-api's cap answer. "off", in any letter case, lifts the
cap of pay-as-you-go accounts (subscription_tier bot_service) and of no other tier; any other value, or
unset, enforces every cap. The admin account's 0 and a cap of 0 or below hold whatever the switch
says (a guard, not a limit)."""
import pytest

from vexa_identity.signin import admin_account as aa
from conftest import requires_docker
from test_admin_account import ADMIN, PERSON, _h, _mk, _token, _who, client  # noqa: F401  (fixture reuse)

SWITCH = [("off", True), ("OFF", True), ("Off", True), (" off", True), ("on", False), ("", False), (None, False),
          ("no", False), ("NO", False), ("false", False), ("0", False)]
TIERS = ["individual", "startup", "standard", "api_key_trial", "commitment_25", None]


def _set(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("VEXA_BOT_LIMITS", raising=False)
    else:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)


def _tier(client, uid, tier):
    from test_stack_admin_api import _admin
    r = client.patch(f"/admin/users/{uid}", json={"data": {"subscription_tier": tier}}, headers=_admin())
    assert r.status_code == 200, r.text


def _answers(client, uid):
    who = _who(client, _token(client, uid))
    ctx = client.get(f"/internal/users/{uid}/bot-context", headers=_h()).json()
    return who["max_concurrent"], ctx["max_concurrent"]


@requires_docker
@pytest.mark.parametrize("value,lifted", SWITCH)
def test_pay_as_you_go_is_lifted_only_by_off(client, monkeypatch, value, lifted):
    uid = _mk(client, PERSON)
    _tier(client, uid, "bot_service")
    cap = _answers(client, uid)[0]          # the autouse fixture has the switch on: the user's own cap
    assert isinstance(cap, int) and cap > 0
    _set(monkeypatch, value)
    assert _answers(client, uid) == ((None, None) if lifted else (cap, cap))


@requires_docker
@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("value", ["off", "on", None])
def test_every_other_tier_keeps_its_cap(client, monkeypatch, tier, value):
    uid = _mk(client, PERSON)
    if tier is not None:
        _tier(client, uid, tier)
    cap = _answers(client, uid)[0]
    assert isinstance(cap, int) and cap > 0
    _set(monkeypatch, value)
    assert _answers(client, uid) == (cap, cap)


@requires_docker
def test_way_back(client, monkeypatch):
    uid = _mk(client, PERSON)
    _tier(client, uid, "bot_service")
    cap = _answers(client, uid)[0]
    for value, expect in [("off", None), ("on", cap), ("off", None), (None, cap)]:
        _set(monkeypatch, value)
        assert _answers(client, uid) == (expect, expect)


@requires_docker
@pytest.mark.parametrize("value", ["on", "off"])
def test_admin_account_launches_no_bot_either_way(client, monkeypatch, value):
    monkeypatch.setenv(aa.ENV_KEY, ADMIN)
    uid = _mk(client, ADMIN)
    _tier(client, uid, "bot_service")
    _set(monkeypatch, value)
    assert _answers(client, uid) == (0, 0)


@requires_docker
@pytest.mark.parametrize("tier", ["bot_service", "individual"])
@pytest.mark.parametrize("value", ["on", "off", None])
def test_a_cap_of_zero_stays_no_bots_either_way(client, monkeypatch, tier, value):
    from test_stack_admin_api import _admin
    uid = _mk(client, PERSON)
    _tier(client, uid, tier)
    r = client.patch(f"/admin/users/{uid}", json={"max_concurrent_bots": 0}, headers=_admin())
    assert r.status_code == 200, r.text
    _set(monkeypatch, value)
    assert _answers(client, uid) == (0, 0)


@pytest.mark.parametrize("value,lifted", SWITCH)
def test_bot_cap(monkeypatch, value, lifted):
    from vexa_identity.bot_limits import limits
    _set(monkeypatch, value)
    payg = {"subscription_tier": "bot_service"}
    assert limits.bot_cap(0, data=payg) == 0
    assert limits.bot_cap(-1, data=payg) == 0
    assert limits.bot_cap(5, data=payg) == (None if lifted else 5)
    for data in ({"subscription_tier": "individual"}, {"subscription_tier": "BOT_SERVICE"}, {}, None, "bot_service"):
        assert limits.bot_cap(5, data=data) == 5
    assert limits.bot_cap(5) == 5
