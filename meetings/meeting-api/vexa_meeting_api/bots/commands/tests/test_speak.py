"""Speak in a live meeting (#1866) — ``POST``/``DELETE /bots/{platform}/{native}/speak``.

  * ``POST`` publishes ONE ``acts.v1`` ``speak`` (carrying the response's ``request_id`` as ``id``) on
    the chosen bot's ``bot_commands:meeting:{id}`` channel — the caller's own newest active,
    voice-enabled row — or refuses with the documented code, publishing nothing.
  * Only the meeting's OWNER may do either: not an editor of its workspace, not the payer of a room's
    meeting.
  * ``DELETE`` publishes ``speak_stop`` to every voice-enabled bot it resolves; it does not need
    ``active`` and is not rate-limited.
  * Unless ``VEXA_BOT_VOICE`` is on, both answer 409 and publish nothing.
  * The audit lines carry who, which meeting, the request id and the length — never the spoken words.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.meeting.sharing.access_list import ROOM_PRINCIPAL
from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher

OWNER, MEMBER, STRANGER = 7, 8, 9
WS = "ws_team"
PLAT, NATIVE = "google_meet", "abc-defg-hij"
URL = f"/bots/{PLAT}/{NATIVE}/speak"


def _contract(rel: str) -> dict:
    for parent in Path(__file__).resolve().parents:
        if (parent / rel).is_file():
            return json.loads((parent / rel).read_text())
    raise FileNotFoundError(rel)


def _validator(rel: str, defn: str) -> Draft202012Validator:
    root = _contract(rel)
    resource = Resource.from_contents(root, default_specification=DRAFT202012)
    registry = Registry().with_resource(uri=root["$id"], resource=resource)
    return Draft202012Validator({"$ref": f"{root['$id']}#/$defs/{defn}"}, registry=registry)


ACT = _validator("meetings/shared/contracts/acts.v1/acts.schema.json", "Act")


@pytest.fixture(autouse=True)
def _bots_have_a_voice(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_VOICE", "true")


class Bus(InMemoryCommandPublisher):
    """The command bus; ``receivers`` is what redis answers (1 = the bot is subscribed)."""

    def __init__(self, receivers: int = 1, down: bool = False) -> None:
        super().__init__()
        self.receivers = receivers
        self.down = down

    async def publish(self, channel, message):
        if self.down:
            raise ConnectionError("redis down")
        await super().publish(channel, message)
        return self.receivers

    def acts(self) -> list[tuple[str, dict]]:
        return [(c, json.loads(m)) for c, m in self.published]


class Roles:
    def __init__(self, roles=None) -> None:
        self.roles = roles or {}

    async def role_of(self, user_id, workspace_id):
        return self.roles.get((user_id, workspace_id))


def _seed(repo, *, status="active", voice=True, workspace_id=None, stop_requested=False,
          native=NATIVE, user=OWNER, room=False):
    data = {}
    if room:
        data[ROOM_PRINCIPAL] = WS
    if voice:
        data["voice_agent_enabled"] = True
    if workspace_id:
        data["workspace_id"] = workspace_id
    if stop_requested:
        data["stop_requested"] = True
    m = asyncio.run(repo.create_meeting(user_id=user, platform=PLAT, native_meeting_id=native, data=data))
    sid = f"sess-{m['id']}"
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid=sid))
    if status != "requested":
        asyncio.run(repo.update_meeting_status(session_uid=sid, status=status))
    return m["id"]


def _live(bus=None, roles=None):
    repo, bus = InMemoryMeetingRepo(), bus or Bus()
    app = create_app(meeting_repo=repo, command_publisher=bus, workspace_roles=roles or Roles())
    return TestClient(app), repo, bus


def _h(user=OWNER, workspaces=None) -> dict:
    h = {"x-user-id": str(user)}
    if workspaces:
        h["x-user-workspaces"] = workspaces
    return h


# ── A1 · the owner speaks: 200 queued, exactly one valid act ────────────────────────────────────


def test_owner_speak_publishes_one_speak_act_carrying_the_request_id():
    client, repo, bus = _live()
    mid = _seed(repo)

    r = client.post(URL, headers=_h(), json={"text": "hi"})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {"status": "queued", "request_id": body["request_id"], "meeting_id": mid,
                    "platform": PLAT, "native_meeting_id": NATIVE, "chars": 2}
    assert bus.acts() == [(f"bot_commands:meeting:{mid}",
                           {"action": "speak", "text": "hi", "id": body["request_id"]})]
    ACT.validate(bus.acts()[0][1])


def test_a_voice_preset_rides_the_act_and_auto_does_not():
    client, repo, bus = _live()
    _seed(repo)

    assert client.post(URL, headers=_h(), json={"text": "a", "voice": "af_bella"}).status_code == 200
    assert client.post(URL, headers=_h(), json={"text": "b", "voice": "auto"}).status_code == 200

    first, second = bus.acts()[0][1], bus.acts()[1][1]
    assert first["voice"] == "af_bella"
    assert "voice" not in second
    for _, act in bus.acts():
        ACT.validate(act)


def test_mcp_and_unknown_fields_are_accepted_and_ignored():
    client, repo, bus = _live()
    _seed(repo)

    r = client.post(URL, headers=_h(), json={"text": "hi", "language": "en", "asked_by_a_human": True,
                                             "format": "pcm", "sample_rate": 24000, "provider": "x",
                                             "something_else": 1})

    assert r.status_code == 200, r.text
    assert set(bus.acts()[0][1]) == {"action", "text", "id"}


def test_only_the_newest_active_voice_bot_speaks():
    client, repo, bus = _live()
    _seed(repo)
    newest = _seed(repo)

    assert client.post(URL, headers=_h(), json={"text": "hi"}).status_code == 200

    assert [c for c, _ in bus.acts()] == [f"bot_commands:meeting:{newest}"]


# ── A2 · who may speak ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("verb", ["POST", "DELETE"])
@pytest.mark.parametrize("role", ["owner", "contributor", "reader"])
def test_a_workspace_member_who_does_not_own_the_meeting_gets_404(verb, role):
    client, repo, bus = _live(roles=Roles({(MEMBER, WS): role}))
    _seed(repo, workspace_id=WS)

    r = client.request(verb, URL, headers=_h(MEMBER, WS), json={"text": "hi"} if verb == "POST" else None)

    assert r.status_code == 404, r.text
    assert bus.published == []


@pytest.mark.parametrize("verb", ["POST", "DELETE"])
def test_the_payer_of_a_rooms_meeting_is_not_its_owner(verb):
    client, repo, bus = _live(roles=Roles({(OWNER, WS): "owner"}))
    _seed(repo, workspace_id=WS, room=True)

    r = client.request(verb, URL, headers=_h(OWNER, WS), json={"text": "hi"} if verb == "POST" else None)

    assert r.status_code == 404, r.text
    assert bus.published == []


def test_a_rooms_bot_is_passed_over_for_the_callers_own():
    client, repo, bus = _live()
    own = _seed(repo)
    _seed(repo, workspace_id=WS, room=True)

    assert client.post(URL, headers=_h(), json={"text": "hi"}).status_code == 200
    assert client.delete(URL, headers=_h()).json()["bots"] == 1
    assert {c for c, _ in bus.acts()} == {f"bot_commands:meeting:{own}"}


def test_a_stranger_gets_404():
    client, repo, bus = _live()
    _seed(repo, workspace_id=WS)

    r = client.post(URL, headers=_h(STRANGER), json={"text": "hi"})

    assert r.status_code == 404
    assert bus.published == []


# ── A3 · 409: the bot cannot speak right now ────────────────────────────────────────────────────


@pytest.mark.parametrize("seed", [
    {"status": "joining"},
    {"status": "awaiting_admission"},
    {"voice": False},
    {"stop_requested": True},
])
def test_a_bot_that_cannot_speak_is_409_and_nothing_is_published(seed):
    client, repo, bus = _live()
    _seed(repo, **seed)

    r = client.post(URL, headers=_h(), json={"text": "hi"})

    assert r.status_code == 409, r.text
    assert bus.published == []


def test_a_bot_without_the_voice_flag_says_how_to_fix_it():
    client, repo, _ = _live()
    _seed(repo, voice=False)

    r = client.post(URL, headers=_h(), json={"text": "hi"})

    assert r.json()["detail"] == ("this bot was started without voice_agent_enabled: true, so it "
                                  "cannot speak — start a bot with that flag")


def test_no_bot_listening_is_409():
    client, repo, _ = _live(bus=Bus(receivers=0))
    _seed(repo)

    r = client.post(URL, headers=_h(), json={"text": "hi"})

    assert r.status_code == 409


def test_bus_down_is_503():
    client, repo, _ = _live(bus=Bus(down=True))
    _seed(repo)

    r = client.post(URL, headers=_h(), json={"text": "hi"})

    assert r.status_code == 503


# ── A4 · malformed requests ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("body", [
    {},
    {"text": ""},
    {"text": "   "},
    {"text": 5},
    {"text": "x" * 501},
    {"text": "hi", "voice": "bad voice!"},
    {"text": "hi", "voice": "v" * 65},
    {"text": "hi", "audio_base64": "AAAA"},
    {"text": "hi", "audio_url": "https://example.com/a.wav"},
    ["not", "an", "object"],
])
def test_a_malformed_body_is_422(body):
    client, repo, bus = _live()
    _seed(repo)

    r = client.post(URL, headers=_h(), json=body)

    assert r.status_code == 422, r.text
    assert bus.published == []


def test_pcm_is_normalized_to_self_describing_wav():
    client, repo, bus = _live()
    _seed(repo)
    pcm = b"\x00\x00\x10\x00" * 20
    response = client.post(URL, headers=_h(), json={
        "audio_base64": base64.b64encode(pcm).decode(), "format": "pcm", "sample_rate": 24000})
    assert response.status_code == 200, response.text
    act = bus.acts()[-1][1]
    assert act["action"] == "speak_audio" and act["id"] == response.json()["request_id"]
    assert response.json()["seconds"] == 0.0 and "chars" not in response.json()
    ACT.validate(act)
    with wave.open(io.BytesIO(base64.b64decode(act["audioBase64"])), "rb") as wav:
        assert wav.getframerate() == 24000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.readframes(wav.getnframes()) == pcm


def _wav(seconds: int, *, rate: int, width: int = 2, extra: bytes = b"") -> str:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"\1" * (seconds * rate * width))
    return base64.b64encode(out.getvalue() + extra).decode()


def test_a_wav_is_written_again_so_only_samples_reach_the_bot():
    client, repo, bus = _live()
    _seed(repo)
    r = client.post(URL, headers=_h(), json={"audio_base64": _wav(2, rate=16000, extra=b"trailing")})
    assert r.status_code == 200 and r.json()["seconds"] == 2.0, r.text
    assert bus.acts()[-1][1]["audioBase64"] == _wav(2, rate=16000)


def test_a_body_with_audio_over_1_mib_is_413():
    client, repo, bus = _live()
    _seed(repo)
    r = client.post(URL, headers=_h(), json={"audio_base64": "A" * (1024 * 1024)})
    assert r.status_code == 413 and bus.published == []


def test_a_large_body_is_413_even_when_its_text_names_audio():
    client, repo, _ = _live()
    _seed(repo)
    r = client.post(URL, headers=_h(), json={"text": "hi", "padding": '"audio_base64"' + "x" * 16_384})
    assert r.status_code == 413


def _patched_wav(at: int, value: bytes) -> str:
    """A second of silence whose header says ``value`` at offset ``at``."""
    raw = bytearray(base64.b64decode(_wav(1, rate=8000)))
    raw[at:at + len(value)] = value
    return base64.b64encode(bytes(raw)).decode()


@pytest.mark.parametrize("body", [
    {"audio_base64": "eA==", "format": "mp3"},
    {"audio_base64": "not base64", "format": "wav"},
    {"audio_base64": ""},
    {"audio_base64": base64.b64encode(b"RIFF....WAVEjunk").decode()},
    {"audio_base64": base64.b64encode(b"\0" * 3).decode(), "format": "pcm"},
    {"audio_base64": base64.b64encode(b"\0" * 8).decode(), "format": "pcm", "sample_rate": 1},
    {"audio_base64": base64.b64encode(b"\0" * (8000 * 2 * 40)).decode(), "format": "pcm", "sample_rate": True},
    {"audio_base64": _wav(61, rate=8000, width=1)},
    {"audio_base64": _patched_wav(16, b"\xff\xff\xff\x7f")},       # a chunk larger than the file
    {"audio_base64": _patched_wav(34, b"\x28\x00")},               # 40 bits a sample
    {"audio_base64": _patched_wav(34, b"\x00\x00")},               # 0 bits a sample
])
def test_audio_that_cannot_be_played_is_422(body):
    client, repo, bus = _live()
    _seed(repo)
    assert client.post(URL, headers=_h(), json=body).status_code == 422
    assert bus.published == []


def test_exactly_500_characters_is_accepted():
    client, repo, _ = _live()
    _seed(repo)

    assert client.post(URL, headers=_h(), json={"text": "x" * 500}).status_code == 200


def test_a_body_nested_too_deep_is_422():
    client, repo, bus = _live()
    _seed(repo)
    assert client.post(URL, headers=_h(), content=b"[" * 200_000).status_code == 422
    assert bus.published == []


def test_a_body_that_is_not_json_is_422():
    client, repo, _ = _live()
    _seed(repo)

    r = client.post(URL, headers={**_h(), "content-type": "application/json"}, content=b"{nope")

    assert r.status_code == 422


@pytest.mark.parametrize("platform", ["voice_note", "browser_session", "vexa_call", "skype"])
def test_a_platform_without_a_meeting_to_speak_into_is_422(platform):
    client, _, _ = _live()

    r = client.post(f"/bots/{platform}/{NATIVE}/speak", headers=_h(), json={"text": "hi"})

    assert r.status_code == 422


def test_a_body_over_16_kib_is_413():
    client, repo, bus = _live()
    _seed(repo)

    r = client.post(URL, headers=_h(), json={"text": "hi", "padding": "x" * 16_384})

    assert r.status_code == 413
    assert bus.published == []


def test_no_identity_is_401():
    client, repo, _ = _live()
    _seed(repo)

    assert client.post(URL, json={"text": "hi"}).status_code == 401
    assert client.delete(URL).status_code == 401


# ── A5 · the per-meeting limit ──────────────────────────────────────────────────────────────────


def test_the_seventh_speak_in_a_minute_is_429_and_not_published_and_chat_is_unaffected():
    client, repo, bus = _live()
    _seed(repo)

    codes = [client.post(URL, headers=_h(), json={"text": f"n{i}"}).status_code for i in range(7)]

    assert codes == [200] * 6 + [429]
    assert len(bus.published) == 6
    r = client.post(URL, headers=_h(), json={"text": "again"})
    assert int(r.headers["Retry-After"]) >= 1
    chat = client.post(f"/bots/{PLAT}/{NATIVE}/chat", headers=_h(), json={"text": "still fine"})
    assert chat.status_code == 200, chat.text


# ── A6 · DELETE stops speech ────────────────────────────────────────────────────────────────────


def test_delete_sends_speak_stop_without_needing_active():
    client, repo, bus = _live()
    mid = _seed(repo, status="joining")

    r = client.delete(URL, headers=_h())

    assert r.status_code == 200, r.text
    assert r.json() == {"status": "stop_sent", "bots": 1}
    assert bus.acts() == [(f"bot_commands:meeting:{mid}", {"action": "speak_stop"})]
    ACT.validate(bus.acts()[0][1])


def test_delete_reaches_every_owned_bot_and_is_not_rate_limited():
    client, repo, bus = _live()
    a, b = _seed(repo), _seed(repo)
    for i in range(6):
        client.post(URL, headers=_h(), json={"text": f"n{i}"})
    bus.published.clear()

    r = client.delete(URL, headers=_h())

    assert r.status_code == 200
    assert r.json()["bots"] == 2
    assert sorted(c for c, _ in bus.acts()) == sorted([f"bot_commands:meeting:{a}",
                                                       f"bot_commands:meeting:{b}"])


def test_delete_sends_nothing_to_a_bot_started_without_the_voice_flag():
    client, repo, bus = _live()
    _seed(repo, voice=False)

    r = client.delete(URL, headers=_h())

    assert r.status_code == 409, r.text
    assert "voice_agent_enabled" in r.json()["detail"]
    assert bus.published == []


def test_delete_passes_over_the_bot_without_the_voice_flag():
    client, repo, bus = _live()
    speaking = _seed(repo)
    _seed(repo, voice=False)

    r = client.delete(URL, headers=_h())

    assert r.json() == {"status": "stop_sent", "bots": 1}
    assert [c for c, _ in bus.acts()] == [f"bot_commands:meeting:{speaking}"]


def test_delete_by_a_stranger_is_404():
    client, repo, _ = _live()
    _seed(repo)

    assert client.delete(URL, headers=_h(STRANGER)).status_code == 404


def test_delete_with_nothing_listening_is_409_and_bus_down_is_503():
    for bus, code in ((Bus(receivers=0), 409), (Bus(down=True), 503)):
        client, repo, _ = _live(bus=bus)
        _seed(repo)
        assert client.delete(URL, headers=_h()).status_code == code


# ── A7 · a deployment whose bots have no voice ──────────────────────────────────────────────────


@pytest.mark.parametrize("value", [None, "", "false", "0"])
@pytest.mark.parametrize("verb, body", [
    ("POST", {"text": "hi"}),
    ("POST", {"audio_base64": base64.b64encode(b"\0" * 480).decode(), "format": "pcm"}),
    ("DELETE", None),
])
def test_without_a_voice_both_routes_are_409_and_publish_nothing(monkeypatch, value, verb, body):
    if value is None:
        monkeypatch.delenv("VEXA_BOT_VOICE")
    else:
        monkeypatch.setenv("VEXA_BOT_VOICE", value)
    client, repo, bus = _live()
    _seed(repo)

    r = client.request(verb, URL, headers=_h(), json=body)

    assert r.status_code == 409, r.text
    assert r.json()["detail"].startswith("bots cannot speak on this deployment")
    assert bus.published == []


def test_without_a_voice_a_stranger_still_gets_404(monkeypatch):
    monkeypatch.delenv("VEXA_BOT_VOICE")
    client, repo, _ = _live()
    _seed(repo)

    for verb, body in (("POST", {"text": "hi"}), ("DELETE", None)):
        assert client.request(verb, URL, headers=_h(STRANGER), json=body).status_code == 404


# ── audit: who, which meeting, the request id — never the words ─────────────────────────────────


def test_the_audit_lines_never_carry_the_spoken_text(capsys):
    client, repo, _ = _live()
    _seed(repo)
    secret = "the merger closes on Friday"

    capsys.readouterr()
    ok = client.post(URL, headers=_h(), json={"text": secret})
    client.post(URL, headers=_h(STRANGER), json={"text": secret})
    client.delete(URL, headers=_h())

    assert ok.status_code == 200
    out = capsys.readouterr()
    logged = out.out + out.err
    assert "bot_speak_queued" in logged
    assert "bot_speak_refused" in logged
    assert "bot_speak_stop_sent" in logged
    assert ok.json()["request_id"] in logged
    assert secret not in logged
