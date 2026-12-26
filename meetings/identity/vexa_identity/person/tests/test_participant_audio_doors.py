"""The person's routes over the address of their live sound, and what a bot's start reads of it.

Same Postgres harness as `test_user_webhook_response.py` (skips without docker).
"""
from conftest import requires_docker
from test_stack_admin_api import _admin
from vexa_identity.person.tests.test_user_webhook_response import _keys, client  # noqa: F401 — the fixture

pytestmark = requires_docker

DOOR = "/user/participant-audio"
URL = "wss://sound.example.com/in"


def _context(client, uid):
    from test_stack_admin_api import INTERNAL_SECRET
    r = client.get(f"/internal/users/{uid}/bot-context", headers={"X-Internal-Secret": INTERNAL_SECRET})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_secret_is_shown_once_and_reaches_the_start_of_a_bot(client):  # noqa: F811
    uid, full, _bot, tx = _keys(client, "sound@example.com")
    h = {"X-API-Key": full}
    assert client.get(DOOR, headers=h).json() == {"url": None, "secret_set": False, "secret": None}
    assert "participant_audio" not in _context(client, uid)

    saved = client.put(DOOR, headers=h, json={"url": URL})
    assert saved.status_code == 200, saved.text
    secret = saved.json()["secret"]
    assert len(secret) >= 32
    for read in (client.get(DOOR, headers=h), client.get(DOOR, headers={"X-API-Key": tx}),
                 client.get("/user/webhook", headers=h), client.get(f"/admin/users/{uid}", headers=_admin())):
        assert read.status_code == 200 and secret not in read.text
    assert _context(client, uid)["participant_audio"] == {"url": URL, "secret": secret}

    again = client.put(DOOR, headers=h, json={"url": URL}).json()["secret"]
    assert again != secret and _context(client, uid)["participant_audio"]["secret"] == again

    assert client.delete(DOOR, headers=h).json()["url"] is None
    assert "participant_audio" not in _context(client, uid)


def test_a_refused_address_leaves_the_saved_one(client):  # noqa: F811
    uid, full, _bot, _tx = _keys(client, "sound-refused@example.com")
    h = {"X-API-Key": full}
    assert client.put(DOOR, headers=h, json={"url": URL}).status_code == 200
    for url in ("ws://sound.example.com/in", "wss://127.0.0.1/in", "wss://sound.example.com/in?key=1"):
        assert client.put(DOOR, headers=h, json={"url": url}).status_code == 422
    assert _context(client, uid)["participant_audio"]["url"] == URL


def test_no_key_and_a_worker_token_are_refused(client):  # noqa: F811
    for headers in ({}, {"X-API-Key": "vxd_not-a-persons-key"}):
        assert client.get(DOOR, headers=headers).status_code in (401, 403)
        assert client.put(DOOR, headers=headers, json={"url": URL}).status_code in (401, 403)
