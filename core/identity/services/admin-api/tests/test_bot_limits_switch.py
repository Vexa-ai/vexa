"""The bot limit switch (VEXA_BOT_LIMITS) at admin-api's cap answer: on, off, unset, the way back,
and the admin account's 0, which holds whatever the switch says (a guard, not a limit)."""
import pytest

from admin_api.app import admin_account as aa
from conftest import requires_docker
from test_admin_account import ADMIN, PERSON, _h, _mk, _token, _who, client  # noqa: F401  (fixture reuse)


def _answers(client, uid):
    who = _who(client, _token(client, uid))
    ctx = client.get(f"/internal/users/{uid}/bot-context", headers=_h()).json()
    return who["max_concurrent"], ctx["max_concurrent"]


@requires_docker
@pytest.mark.parametrize("value,on", [("on", True), ("ON", False), (" on", False), ("off", False), (None, False), ("yes", False)])
def test_switch_at_validate_and_bot_context(client, monkeypatch, value, on):
    uid = _mk(client, PERSON)
    cap = _answers(client, uid)[0]          # the autouse fixture has it on: the user's own cap
    assert isinstance(cap, int) and cap > 0
    if value is None:
        monkeypatch.delenv("VEXA_BOT_LIMITS", raising=False)
    else:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)
    assert _answers(client, uid) == ((cap, cap) if on else (None, None))


@requires_docker
def test_way_back(client, monkeypatch):
    uid = _mk(client, PERSON)
    cap = _answers(client, uid)[0]
    for value, expect in [("off", None), ("on", cap), ("off", None), ("on", cap)]:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)
        assert _answers(client, uid) == (expect, expect)


@requires_docker
@pytest.mark.parametrize("value", ["on", "off"])
def test_admin_account_launches_no_bot_either_way(client, monkeypatch, value):
    monkeypatch.setenv(aa.ENV_KEY, ADMIN)
    uid = _mk(client, ADMIN)
    monkeypatch.setenv("VEXA_BOT_LIMITS", value)
    assert _answers(client, uid) == (0, 0)


@requires_docker
@pytest.mark.parametrize("value", ["on", "off", None])
def test_a_cap_of_zero_stays_no_bots_either_way(client, monkeypatch, value):
    from test_stack_admin_api import _admin
    uid = _mk(client, PERSON)
    r = client.patch(f"/admin/users/{uid}", json={"max_concurrent_bots": 0}, headers=_admin())
    assert r.status_code == 200, r.text
    if value is None:
        monkeypatch.delenv("VEXA_BOT_LIMITS", raising=False)
    else:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)
    assert _answers(client, uid) == (0, 0)


@pytest.mark.parametrize("value", ["on", "off", None])
def test_bot_cap_keeps_zero_and_below(monkeypatch, value):
    from admin_api.app import validate
    if value is None:
        monkeypatch.delenv("VEXA_BOT_LIMITS", raising=False)
    else:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)
    assert validate.bot_cap(0) == 0
    assert validate.bot_cap(-1) == 0
    assert validate.bot_cap(5) == (5 if value == "on" else None)
