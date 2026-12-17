"""The bot limit switch (VEXA_BOT_LIMITS) at admin-api's cap answer: on, off, unset, and the way back."""
import pytest

from test_stack_admin_api import client, _admin, INTERNAL_SECRET  # noqa: F401  (fixture reuse)


def _user_with_cap(client, email, cap):
    r = client.post("/admin/users", headers=_admin(), json={"email": email, "max_concurrent_bots": cap})
    assert r.status_code in (200, 201), r.text
    uid = r.json()["id"]
    token = client.post(f"/admin/users/{uid}/tokens?scope=bot", headers=_admin()).json()["token"]
    return uid, token


def _answers(client, uid, token):
    v = client.post("/internal/validate", headers={"X-Internal-Secret": INTERNAL_SECRET}, json={"token": token})
    b = client.get(f"/internal/users/{uid}/bot-context", headers={"X-Internal-Secret": INTERNAL_SECRET})
    assert v.status_code == 200 and b.status_code == 200, (v.text, b.text)
    return v.json()["max_concurrent"], b.json()["max_concurrent"]


@pytest.mark.parametrize("value,expect", [("on", 1), ("ON", 1), ("off", None), (None, None), ("yes", None)])
def test_switch(client, monkeypatch, value, expect):
    if value is None:
        monkeypatch.delenv("VEXA_BOT_LIMITS", raising=False)
    else:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)
    uid, token = _user_with_cap(client, f"lane-e-{value}@test.invalid", 1)
    assert _answers(client, uid, token) == (expect, expect)


def test_way_back(client, monkeypatch):
    uid, token = _user_with_cap(client, "lane-e-way-back@test.invalid", 1)
    for value, expect in [("on", 1), ("off", None), ("on", 1)]:
        monkeypatch.setenv("VEXA_BOT_LIMITS", value)
        assert _answers(client, uid, token) == (expect, expect)
