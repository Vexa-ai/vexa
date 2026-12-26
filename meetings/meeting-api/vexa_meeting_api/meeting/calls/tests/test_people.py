"""The people of a call: who can open the link, what they are given, and what they can change."""
from __future__ import annotations

import base64
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.meeting.calls import Calls
from vexa_meeting_api.meeting.calls.errors import NoSuchCall
from vexa_meeting_api.meeting.calls.fakes import InMemoryCallRooms
from vexa_meeting_api.meeting.calls.http_livekit import LiveKitRefused, RoomService
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig
from vexa_meeting_api.meeting.calls.seat import account_identity

SECRET = "s" * 32
CFG = LiveKitConfig(url="wss://calls.example.test", api_key="APIkey1", api_secret=SECRET,
                    internal_url_override="ws://livekit:7880")
OWNER, OTHER = {"x-user-id": "7"}, {"x-user-id": "8"}


def _claims(token: str) -> dict:
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


class Call:
    """A call its owner started, and the requests people make to it."""

    def __init__(self, client: TestClient, rooms: InMemoryCallRooms):
        self.client, self.rooms = client, rooms
        started = client.post("/bots", headers=OWNER, json={"platform": "vexa_call"})
        assert started.status_code == 201, started.text
        self.room = started.json()["native_meeting_id"]
        self.invite = self.post("link", OWNER).json()["invite"]

    def post(self, door: str, headers=None, **body):
        return self.client.post(f"/calls/{self.room}/{door}", headers=headers or {}, json=body)

    def enter(self, joined: dict) -> dict:
        """What the LiveKit server does with a token: the person is in the room."""
        claims = _claims(joined["token"])
        person = {"identity": claims["sub"], "name": claims["name"], "attributes": dict(claims["attributes"])}
        self.rooms.rooms[self.room].setdefault("participants", []).append(person)
        return person


@pytest.fixture()
def call(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt:8000/v1/audio/transcriptions")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "stt-token")
    rooms = InMemoryCallRooms()
    app = create_app(meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient(),
                     token_secret="test-admin-token", calls=Calls(CFG, rooms))
    return Call(TestClient(app), rooms)


def test_a_guest_with_the_link_joins_this_room_only_under_the_name_they_typed(call):
    r = call.post("guest", invite=call.invite, name="  Ada   Lovelace ")
    assert r.status_code == 200, r.text
    joined = r.json()
    claims = _claims(joined["token"])
    assert claims["name"] == joined["name"] == "Ada Lovelace (guest)"
    assert claims["sub"].startswith("g:") and joined["owner"] is False
    assert claims["exp"] - claims["nbf"] == 600
    video = claims["video"]
    assert video["room"] == call.room and "canUpdateOwnMetadata" not in video
    assert not {"roomAdmin", "roomCreate", "roomList", "hidden"} & set(video)
    assert joined["url"] == "wss://calls.example.test"
    assert joined["transcribed"] is True and joined["shared_screen_transcribed"] is True


def test_a_signed_in_person_is_their_account_whatever_the_request_says(call):
    joined = call.post("join", OTHER, invite=call.invite, name="Grace", identity="u:7", user_id=7).json()
    assert joined["identity"] == account_identity(CFG, call.room, 8) and joined["name"] == "Grace" and joined["owner"] is False
    assert call.post("join", OWNER, invite=call.invite, name="Olga").json()["owner"] is True


def test_nobody_in_the_call_can_read_an_account_from_what_the_room_shows(call):
    metadata = call.rooms.rooms[call.room]["metadata"]
    owner = call.post("join", OWNER, invite=call.invite, name="Olga").json()["identity"]
    assert metadata["owner"] == owner and re.fullmatch(r"u:[0-9a-f]{16}", owner)
    assert account_identity(CFG, "call-0123456789ab", 7) != owner


def test_the_servers_key_is_in_no_answer(call):
    texts = [call.post("link", OWNER).text, call.post("look", invite=call.invite).text,
             call.post("guest", invite=call.invite, name="Ada").text]
    assert not any(SECRET in t or "livekit:7880" in t for t in texts)


def test_a_wrong_link_an_ended_call_and_no_call_are_one_answer(call):
    answers = [call.post("look", invite="x" * 32), call.post("guest", name="Ada"),
               call.post("guest", invite=None, name="Ada"), call.post("look", invite="\u00e9" * 32),
               call.client.post("/calls/call-000000000000/look", json={"invite": call.invite}),
               call.client.post("/calls/other/look", json={"invite": call.invite})]
    call.rooms.rooms[call.room]["metadata"]["ended"] = True
    answers += [call.post("look", invite=call.invite), call.post("guest", invite=call.invite, name="Ada"),
                call.post("link", OWNER)]
    assert {(r.status_code, r.text) for r in answers} == {(404, answers[0].text)}


def test_the_owner_still_empties_a_room_whose_meeting_has_ended(call):
    joined = call.post("guest", invite=call.invite, name="Ada").json()
    call.enter(joined)
    call.rooms.rooms[call.room]["metadata"]["ended"] = True
    out = f"/calls/{call.room}/participants/{joined['identity']}"
    assert call.client.delete(out, headers=OTHER).status_code == 404
    assert call.client.delete(out, headers=OWNER).status_code == 204
    assert call.client.delete(f"/calls/{call.room}", headers=OTHER).status_code == 404
    assert call.client.delete(f"/calls/{call.room}", headers=OWNER).status_code == 204
    assert call.room not in call.rooms.rooms


def test_only_the_owner_gets_the_link_and_a_new_one_ends_the_old(call):
    assert call.post("link", OTHER).status_code == 404
    assert call.post("link").status_code == 401
    assert call.post("link", OWNER).json()["invite"] == call.invite
    renewed = call.post("link", OWNER, renew=True).json()["invite"]
    assert renewed != call.invite
    assert call.post("look", invite=call.invite).status_code == 404
    assert call.post("look", invite=renewed).status_code == 200


def test_who_refuses_transcription_is_marked_from_the_first_moment_and_can_change_it(call):
    joined = call.post("guest", invite=call.invite, name="Ada", transcribe=False).json()
    person = call.enter(joined)
    assert person["attributes"] == {"vexa.transcribe": "off"}
    assert call.post("choice", seat=joined["seat"], transcribe=True).status_code == 200
    assert person["attributes"] == {"vexa.transcribe": "on"}
    assert call.post("choice", seat=joined["seat"], transcribe=False).json() == {"transcribe": False}
    assert person["attributes"] == {"vexa.transcribe": "off"}


def test_a_seat_changes_nobody_elses_choice(call):
    ada = call.post("guest", invite=call.invite, name="Ada").json()
    grace = call.post("guest", invite=call.invite, name="Grace").json()
    forged = grace["identity"] + "." + ada["seat"].rpartition(".")[2]
    for seat in (forged, "", None, 5, "u:7.", ada["seat"][:-1]):
        assert call.post("choice", seat=seat, transcribe=False).status_code == 404, seat


def test_a_made_up_seat_asks_the_media_server_nothing(call, monkeypatch):
    seat = call.post("guest", invite=call.invite, name="Ada").json()["seat"]
    asked, read = [], call.rooms.read_metadata

    async def counted(room):
        asked.append(room)
        return await read(room)

    monkeypatch.setattr(call.rooms, "read_metadata", counted)
    assert call.post("choice", seat=seat[:-1], transcribe=False).status_code == 404
    assert asked == []


def test_a_guest_who_reloads_keeps_their_place_only_with_the_link(call):
    first = call.post("guest", invite=call.invite, name="Ada").json()
    again = call.post("guest", invite=call.invite, name="Ada", seat=first["seat"]).json()
    assert again["identity"] == first["identity"]
    assert call.post("guest", name="Ada", seat=first["seat"]).status_code == 404
    owner = call.post("join", OWNER, invite=call.invite, name="Olga").json()
    taken = call.post("guest", invite=call.invite, name="Olga", seat=owner["seat"]).json()
    assert taken["identity"].startswith("g:"), "a guest never becomes an account"


@pytest.mark.parametrize("name", ["", "   ", None, 7, "x" * 81, "\u202e", "(guest)",
                                  "Ada" + " (guest)" * 100_000])
def test_a_name_that_is_none_is_refused(call, name):
    assert call.post("guest", invite=call.invite, name=name).status_code == 422


def test_a_typed_guest_mark_is_not_the_callers_to_write(call):
    joined = call.post("join", OTHER, invite=call.invite, name="Ada (guest)").json()
    assert joined["name"] == "Ada"


def test_the_owner_puts_a_person_out_and_ends_the_call(call):
    person = call.enter(call.post("guest", invite=call.invite, name="Ada").json())
    path = f"/calls/{call.room}/participants/{person['identity']}"
    assert call.client.delete(path, headers=OTHER).status_code == 404
    assert call.client.delete(path, headers=OWNER).status_code == 204
    assert call.client.delete(path, headers=OWNER).status_code == 404
    assert call.client.delete(f"/calls/{call.room}", headers=OTHER).status_code == 404
    assert call.client.delete(f"/calls/{call.room}", headers=OWNER).status_code == 204
    assert call.rooms.deleted == [call.room]


def test_a_deployment_without_calls_says_so(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    client = TestClient(create_app(token_secret="test-admin-token"))
    assert client.get("/calls", headers=OWNER).json() == {"deployed": False}
    assert client.post("/calls/call-000000000000/look", json={"invite": "x"}).status_code == 503


def _service(answer) -> tuple[RoomService, list]:
    asked = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path.rpartition("/")[2], json.loads(request.content)))
        if isinstance(answer, Exception):
            raise answer
        return answer
    return RoomService(CFG, httpx.AsyncClient(transport=httpx.MockTransport(handle))), asked


async def test_the_room_service_reads_the_notice_and_tells_an_absent_person_from_a_failure():
    service, asked = _service(httpx.Response(200, json={"rooms": [
        {"name": "call-x", "metadata": "{\"vexa_call\":2}"}, {"name": "call-a", "metadata": "{\"vexa_call\":1}"}]}))
    assert await service.read_metadata("call-a") == {"vexa_call": 1}
    assert await service.read_metadata("call-b") is None
    assert asked[0] == ("ListRooms", {"names": ["call-a"]})
    service, asked = _service(httpx.Response(404, json={"code": "not_found"}))
    with pytest.raises(NoSuchCall):
        await service.set_attributes("call-a", "g:1", {"vexa.transcribe": "off"})
    assert asked == [("UpdateParticipant", {"room": "call-a", "identity": "g:1",
                                            "attributes": {"vexa.transcribe": "off"}})]
    for broken in (httpx.Response(500), httpx.ConnectError("no")):
        service, _ = _service(broken)
        with pytest.raises(LiveKitRefused):
            await service.remove_participant("call-a", "g:1")


def test_a_full_call_says_so_before_it_gives_a_token(call, monkeypatch):
    monkeypatch.setenv("CALL_MAX_PARTICIPANTS", "2")
    call.enter(call.post("join", OWNER, invite=call.invite, name="Ann").json())
    call.rooms.rooms[call.room]["participants"].append(
        {"identity": f"vexa-listener-{call.room}", "permission": {"hidden": True}})
    second = call.enter(call.post("guest", invite=call.invite, name="Bo").json())
    r = call.post("guest", invite=call.invite, name="Cy")
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {"error": "call_full", "message": "This call is full. Try again when someone has left."}
    # Somebody who is already in takes their own place again; the hidden listener takes none.
    back = call.post("join", OWNER, invite=call.invite, name="Ann")
    assert back.status_code == 200, back.text
    call.rooms.rooms[call.room]["participants"].remove(second)
    assert call.post("guest", invite=call.invite, name="Cy").status_code == 200


def test_a_join_goes_on_when_the_people_in_the_call_cannot_be_counted(call, monkeypatch):
    async def refused(room):
        raise LiveKitRefused("ListParticipants", 503)
    monkeypatch.setattr(call.rooms, "list_participants", refused)
    r = call.post("guest", invite=call.invite, name="Bo")
    assert r.status_code == 200, r.text
    assert r.json()["token"]


def test_a_bad_call_setting_is_named_as_such_on_a_join(call, monkeypatch):
    monkeypatch.setenv("CALL_MAX_PARTICIPANTS", "many")
    r = call.post("guest", invite=call.invite, name="Bo")
    assert r.status_code == 503, r.text
    assert "not set up correctly" in r.json()["detail"]


async def test_the_room_service_tells_a_room_that_is_gone_when_it_lists_people():
    service, asked = _service(httpx.Response(404, json={"code": "not_found"}))
    with pytest.raises(NoSuchCall):
        await service.list_participants("call-a")
    assert asked == [("ListParticipants", {"room": "call-a"})]
    service, _ = _service(httpx.Response(500))
    with pytest.raises(LiveKitRefused):
        await service.list_participants("call-a")
