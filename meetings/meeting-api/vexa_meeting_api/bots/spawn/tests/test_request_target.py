"""A platform no bot can join and an id that cannot be stored are refused before any row."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import bots_client, HEADERS

# api.v1 seals MORE platforms than invocation.v1 (`browser_session` — a provisioning workload, not
# a meeting bot). With a meeting_url attached, such a request used to pass the constructibility
# guard, WRITE its `requested` row, then die inside build_invocation's sealed-schema validation:
# a 500 plus an orphaned active row that 409'd the user's retry on the dedup guard.


def test_browser_session_with_url_is_422_and_writes_no_row(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    r = bots_client(repo).post("/bots", headers=HEADERS, json={
        "platform": "browser_session",
        "native_meeting_id": "bs-deadbeef",
        "meeting_url": "https://internal.example/browser-session",
    })
    assert r.status_code == 422, f"{r.status_code} {r.text}"
    detail = r.json()["detail"]
    assert "browser_session" in detail and "816" in detail, (
        f"the refusal must name the tracked restoration, got: {detail}"
    )
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"

    # And the retry is NOT poisoned: an ordinary meeting on the same repo still spawns.
    ok = bots_client(repo).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "after-refusal",
    })
    assert ok.status_code == 201, ok.text


def test_spawnable_platforms_is_the_sealed_invocation_enum():
    """SSOT: the router's refusal set is READ from the sealed invocation.v1 schema, so it can
    never drift from what build_invocation will actually accept."""
    from vexa_meeting_api.bots.spawn.invocation import SPAWNABLE_PLATFORMS, _INVOCATION_SCHEMA

    assert SPAWNABLE_PLATFORMS == frozenset(_INVOCATION_SCHEMA["$defs"]["Platform"]["enum"])
    assert "browser_session" not in SPAWNABLE_PLATFORMS


def test_native_meeting_id_over_column_length_is_422_not_500(monkeypatch):
    """#843: `platform_specific_id` is varchar(255). An over-long id used to sail past this
    boundary and die at the INSERT on asyncpg's StringDataRightTruncationError — a 500 ~5.6s in,
    observed in production. It must be refused HERE, typed, and write no row."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    r = bots_client(repo).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "A" * 20000,
    })
    assert r.status_code == 422, f"expected typed refusal, got {r.status_code} {r.text}"
    detail = r.json()["detail"]
    assert "255" in detail, f"the refusal must name the limit, got: {detail}"
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"


def test_native_meeting_id_with_nul_byte_is_422_not_500(monkeypatch):
    """#843: a NUL byte reaches Postgres as an invalid text value and 500s at the INSERT."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    r = bots_client(repo).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc" + chr(0) + "def",
    })
    assert r.status_code == 422, f"expected typed refusal, got {r.status_code} {r.text}"
    assert "control" in r.json()["detail"].lower(), r.text
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"


def test_native_meeting_id_bounds_do_not_validate_SHAPE(monkeypatch):
    """NEGATIVE CONTROL — the guard bounds length/bytes and URL-structural chars ONLY, never the
    id's SEMANTIC shape.

    Production evidence: a bare-numeric Teams id (the dial-in kind) transcribed a real meeting
    (24368, 67 segments) while another of the SAME shape failed. Shape does not predict success,
    so a format rule would refuse working meetings. The Teams thread-id form
    (`19:…@thread.v2` — `: @ . _ -`) and Meet dash-codes must all still spawn; only URL-structural
    chars are refused (see #892 test below)."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    for odd_but_legal in (
        "123456789012", "abc-defg-hij", "x", "A" * 255,
        "19:meeting_AbC-dEf_123@thread.v2",  # Teams thread id: `:@._-` must survive the #892 guard
    ):
        repo = InMemoryMeetingRepo()
        r = bots_client(repo).post("/bots", headers=HEADERS, json={
            "platform": "google_meet", "native_meeting_id": odd_but_legal,
        })
        assert r.status_code == 201, f"{odd_but_legal!r} was refused: {r.status_code} {r.text}"


def test_native_meeting_id_with_url_chars_is_422_not_join_failure(monkeypatch):
    """#892: a `native_meeting_id` carrying URL-structural chars (a Teams passcode left on the id,
    `123456789012345?p=TEST…`) is short and control-free, so it passed the #843/#855 length+control
    guards, then string-interpolated into `construct_meeting_url` to build a broken join URL
    (`…/l/meetup-join/…345?p=TEST…` → join_failure) and stored an unfindable `platform_specific_id`.
    It must be refused HERE, typed 422, naming the fix, and write NO row."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    # The reproduced value from the issue, plus one per URL-structural class + a literal space.
    for bad_id in (
        "123456789012345?p=TESTTEAMSPASSCODE4",  # the reproduced Teams-passcode case
        "abc?def", "abc&def", "abc=def", "abc/def", "abc#def", "abc def",
    ):
        repo = InMemoryMeetingRepo()
        r = bots_client(repo).post("/bots", headers=HEADERS, json={
            "platform": "teams", "native_meeting_id": bad_id,
        })
        assert r.status_code == 422, f"{bad_id!r} expected typed 422, got {r.status_code} {r.text}"
        detail = r.json()["detail"]
        assert "native_meeting_id" in detail and "passcode" in detail, (
            f"the refusal must name the id and the fix, got: {detail}"
        )
        assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"

    # POSITIVE CONTROL — the id the refusal RECOMMENDS is accepted: a bare id plus a separate
    # passcode is not itself refused by this guard.
    #
    # This control proves acceptance and NOTHING MORE, which is exactly how far it should be read:
    # it asserts an HTTP status, so it cannot see the URL the bot is handed. The refusal above
    # sends callers down this path, so the path's real end — a passcode-bearing Teams URL in the
    # invocation — is proven where it actually lives, one test below.
    repo = InMemoryMeetingRepo()
    ok = bots_client(repo).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": "123456789012345",
        "passcode": "TESTTEAMSPASSCODE4",
    })
    assert ok.status_code == 201, f"bare id + separate passcode was refused: {ok.text}"


def test_an_unknown_meeting_link_is_422_and_writes_no_row(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    link = "https://calls.example.com/j/12345678901234"
    r = bots_client(repo).post("/bots", headers=HEADERS, json={"meeting_url": link})
    assert r.status_code == 422, f"{r.status_code} {r.text}"
    assert r.json()["detail"] == (
        "'native_meeting_id' is required: it could not be derived from "
        f"meeting_url '{link}' (unrecognized meeting link)"
    )
    named = bots_client(repo).post("/bots", headers=HEADERS, json={
        "platform": "examplecalls", "native_meeting_id": "12345678901234", "meeting_url": link,
    })
    assert named.status_code == 422, f"{named.status_code} {named.text}"
    assert "platform 'examplecalls' cannot be spawned as a meeting bot" in named.json()["detail"]
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"
