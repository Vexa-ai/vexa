"""The rows meeting-api serves: bot accounts, bots, transcripts, recordings, meetings, meeting chat.

One handler per row. Each does the same thing, forward to meeting-api, but the handler is where FastAPI takes a
row's typed path parameters and its place in the match order from, so each row is spelled out. That is why this
file is longer than the others.
"""
from __future__ import annotations

from typing import Literal, Optional, Tuple

import httpx
from fastapi import FastAPI, Path, Request, Response

from vexa_gateway.admission import insufficient_scope_response
from vexa_gateway.forward import Forwarder
from vexa_gateway.route_table import Assembly, route_key
from vexa_gateway.route_table.manifest import CATCH_ALL, params_of
from vexa_gateway.routing.paths import forwarded_param, forwarded_target_error, tail_path

#: The platforms a `{platform}` segment may name (api.v1 `Platform`). Any other value is a 422 before the
#: caller is admitted.
MeetingPlatform = Literal["google_meet", "zoom", "teams", "jitsi", "browser_session", "voice_note", "vexa_call",
                          "upload", "discord", "nextcloud_talk"]

#: A bot account's or sign-in session's id: 32 lowercase hex digits, else a 422.
_HEX32 = r"^[a-f0-9]{32}$"

#: A bundle is one file of up to hundreds of MB. Connecting is as tight as anywhere; reading and writing may
#: pause for up to ten minutes between pieces (a slow uplink, a recording being put together).
BUNDLE_TIMEOUT = httpx.Timeout(connect=10.0, read=600.0, write=600.0, pool=10.0)
BUNDLE_HEADERS = ("content-length", "content-disposition", "x-content-type-options", "cache-control", "retry-after")

#: A recording's bytes: long enough for meeting-api to put the file together before the first piece, and for
#: each piece after it. Never a limit on the whole transfer.
MEDIA_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=10.0)
MEDIA_HEADERS = ("content-length", "content-range", "accept-ranges", "content-disposition", "cache-control",
                 "x-content-type-options")

#: A client waits for the transcript of a recording: the download, the speech-to-text and its retries.
TRANSCRIBE_TIMEOUT_S = 660.0


class MeetingApi:
    """The hop to meeting-api for a request that matched a meetings row."""

    def __init__(self, forwarder: Forwarder, table: Assembly, base_url: str) -> None:
        self._forwarder = forwarder
        self._table = table
        self.base_url = base_url

    def target(self, request: Request) -> Tuple[Optional[str], Optional[Response]]:
        """The meeting-api URL this request goes to, or the refusal.

        The row's own path, or the ``upstream`` its manifest row declares. Each ``{name}`` is filled from what
        the request matched as one opaque segment: ``.``, ``..`` or an encoded separator is refused, anything
        else is percent-encoded. A raw fill would let ``%2E%2E`` move the hop to another route than the one
        whose scopes were checked.
        """
        row = route_key(request)
        if row is None or self._table.owner_of.get(row) != "meetings":
            return None, insufficient_scope_response()
        refusal = forwarded_target_error(request)
        if refusal is not None:
            return None, refusal
        path = self._table.upstream.get(row, row[1])
        for name in params_of(path):
            segment, refusal = forwarded_param(str(request.path_params.get(name, "")), request)
            if refusal is not None:
                return None, refusal
            path = path.replace("{" + name + "}", segment, 1)
        if path.endswith(CATCH_ALL):
            tail, refusal = tail_path(str(request.path_params.get("path", "")), request)
            if refusal is not None:
                return None, refusal
            path = path[:-len(CATCH_ALL)] + tail
        return f"{self.base_url}{path}", None

    async def forward(self, request: Request, *, timeout: Optional[float] = None) -> Response:
        """Forward to the row's target and return the answer unchanged."""
        url, refusal = self.target(request)
        if refusal is not None:
            return refusal
        return await self._forwarder.buffered(request.method, url, request, timeout=timeout)

    async def forward_file(self, request: Request) -> Response:
        """The same for a meeting bundle, an upload or a calendar file: streamed both ways."""
        url, refusal = self.target(request)
        if refusal is not None:
            return refusal
        return await self._forwarder.streamed(
            request.method, url, request, timeout=BUNDLE_TIMEOUT, keep=BUNDLE_HEADERS,
            default_type="application/json", content=request.stream() if request.method == "POST" else None)

    async def forward_media(self, request: Request) -> Response:
        """The same for a recording's bytes, with the headers a player's range request needs."""
        url, refusal = self.target(request)
        if refusal is not None:
            return refusal
        return await self._forwarder.streamed(
            request.method, url, request, timeout=MEDIA_TIMEOUT, keep=MEDIA_HEADERS,
            default_type="application/octet-stream", retry_connect=True)


def register(app: FastAPI, meeting_api: MeetingApi) -> None:
    """Register every meetings row, in match order."""

    # Bot accounts: saved signed-in browser profiles a bot can join as, and the short sign-in sessions that make
    # one. Only the person who opened a session reads it, which meeting-api decides.
    @app.get("/bot-accounts")
    async def list_bot_accounts(request: Request):
        return await meeting_api.forward(request)

    @app.post("/bot-accounts/sessions", status_code=201)
    async def open_bot_account_session(request: Request):
        return await meeting_api.forward(request)

    # A fresh one-use ticket for the live view of the caller's own open session.
    @app.post("/bot-accounts/sessions/{session_id}/ticket", status_code=201)
    async def bot_account_session_ticket(request: Request,
                                         session_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    @app.get("/bot-accounts/sessions/{session_id}")
    async def get_bot_account_session(request: Request,
                                      session_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    @app.delete("/bot-accounts/sessions/{session_id}")
    async def close_bot_account_session(request: Request,
                                        session_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    # The files of the live view's web client.
    @app.get("/bot-accounts/sessions/{session_id}/view/{path:path}")
    async def view_bot_account_session(path: str, request: Request,
                                       session_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    @app.delete("/bot-accounts/{account_id}")
    async def delete_bot_account(request: Request, account_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    @app.put("/bot-accounts/{account_id}/default")
    async def default_bot_account(request: Request, account_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    @app.post("/bot-accounts/{account_id}/verify", status_code=202)
    async def verify_bot_account(request: Request, account_id: str = Path(pattern=_HEX32)):
        return await meeting_api.forward(request)

    # Bots.
    @app.get("/bots")
    async def list_bots(request: Request):
        return await meeting_api.forward(request)

    @app.post("/bots", status_code=201)
    async def create_bot(request: Request):
        return await meeting_api.forward(request)

    @app.get("/bots/status")
    async def bots_status(request: Request):
        return await meeting_api.forward(request)

    @app.delete("/bots/{platform}/{native_meeting_id}")
    async def stop_bot(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.put("/bots/{platform}/{native_meeting_id}/config", status_code=202)
    async def update_config(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.post("/bots/{platform}/{native_meeting_id}/speak")
    async def speak(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/bots/{platform}/{native_meeting_id}/speak")
    async def stop_speaking(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    # Transcripts. The literal paths come before /transcripts/{platform}/..., so that `by-id`, `share` and `search`
    # are not read as a platform.
    @app.get("/transcripts/by-id/{meeting_id}")
    async def transcript_by_id(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.post("/transcripts/share/accept")
    async def accept_transcript_share(request: Request):
        return await meeting_api.forward(request)

    @app.post("/transcripts/by-id/{meeting_id}/share")
    async def mint_transcript_share_by_id_alias(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    # The earlier path of POST /meetings/{platform}/{native_meeting_id}/share, kept for older clients.
    @app.post("/transcripts/{platform}/{native_meeting_id}/share")
    async def mint_transcript_share_alias(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.get("/transcripts/search")
    async def search_transcripts(request: Request):
        return await meeting_api.forward(request)

    # These two wait at meeting-api until there is something to answer, at most 25 s: less than the forward's own
    # deadline.
    @app.get("/link/events")
    async def link_events(request: Request):
        return await meeting_api.forward(request)

    @app.get("/transcripts/{platform}/{native_meeting_id}/signal")
    async def wait_for_signal(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.get("/transcripts/{platform}/{native_meeting_id}")
    async def transcript(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.get("/transcription/languages")
    async def transcription_languages(request: Request):
        return await meeting_api.forward(request)

    # Who read which meeting. The Meeting API decides who may search it.
    @app.get("/read-log")
    async def search_read_log(request: Request):
        return await meeting_api.forward(request)

    # Recordings.
    @app.get("/recordings")
    async def list_recordings(request: Request):
        return await meeting_api.forward(request)

    @app.get("/recordings/{recording_id}")
    async def get_recording(recording_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/recordings/{recording_id}")
    async def delete_recording(recording_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.get("/recordings/{recording_id}/master")
    async def get_recording_master(recording_id: int, request: Request):
        return await meeting_api.forward(request)

    # A screen recording as HLS: the playlist and the parts it names, one file per request.
    @app.get("/recordings/{recording_id}/hls/{name}")
    async def get_recording_hls(recording_id: int, name: str, request: Request):
        return await meeting_api.forward(request)

    # The recording's bytes, and the same under the path older clients ask for.
    @app.get("/recordings/{recording_id}/media/{media_file_id}/raw")
    async def get_recording_media_raw(recording_id: int, media_file_id: int, request: Request):
        return await meeting_api.forward_media(request)

    @app.get("/recordings/{recording_id}/media/{media_file_id}/download")
    async def get_recording_media_download(recording_id: int, media_file_id: int, request: Request):
        return await meeting_api.forward_media(request)

    # Meetings. A meeting is addressed by its id, or by (platform, native id), which meeting-api resolves to the
    # caller's newest meeting on that link. The `int` id keeps the two apart.
    @app.get("/meetings")
    async def meetings(request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings", status_code=201)
    async def create_planned_meeting(request: Request):
        return await meeting_api.forward(request)

    # Literal segments, before the id: a bundle file or a recording becomes a new meeting of the caller.
    @app.post("/meetings/import")
    async def import_meeting_bundle(request: Request):
        return await meeting_api.forward_file(request)

    @app.get("/meetings/completion-summary")
    async def meetings_completion_summary(request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/upload")
    async def upload_meeting_recording(request: Request):
        return await meeting_api.forward_file(request)

    @app.get("/meetings/{meeting_id}")
    async def meeting(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.get("/meetings/{meeting_id}/export")
    async def export_meeting_bundle(meeting_id: int, request: Request):
        return await meeting_api.forward_file(request)

    @app.post("/meetings/{meeting_id}/export")
    async def export_meeting_bundle_with_parts(meeting_id: int, request: Request):
        return await meeting_api.forward_file(request)

    # The raw copies a bot kept of a meeting. The Meeting API shows and marks them for an instance admin only.
    @app.get("/meetings/{meeting_id}/signal-tapes")
    async def list_signal_tapes(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.put("/meetings/{meeting_id}/signal-tapes/{session_uid}/mark")
    async def mark_signal_tape(meeting_id: int, session_uid: str, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/meetings/{meeting_id}/signal-tapes/{session_uid}/mark")
    async def unmark_signal_tape(meeting_id: int, session_uid: str, request: Request):
        return await meeting_api.forward(request)

    @app.get("/meetings/{meeting_id}/signal-tapes/{session_uid}/{part}")
    async def read_signal_tape(meeting_id: int, session_uid: str, part: str, request: Request):
        return await meeting_api.forward_media(request)

    @app.get("/meetings/{meeting_id}/ics")
    async def planned_meeting_ics(meeting_id: int, request: Request):
        return await meeting_api.forward_file(request)

    @app.patch("/meetings/{meeting_id}")
    async def patch_planned_meeting(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    # Transcribe the recording. The caller waits for the transcript.
    @app.post("/meetings/{meeting_id}/transcribe")
    async def transcribe_meeting(meeting_id: int, request: Request):
        return await meeting_api.forward(request, timeout=TRANSCRIBE_TIMEOUT_S)

    # Take what one person said out of a finished meeting. The name is in the body, never in the URL.
    @app.post("/meetings/{meeting_id}/speakers/erase")
    async def erase_meeting_speaker(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    # The voices of a voice note (beta). Telling them apart waits for the separator.
    @app.post("/meetings/voice_note/{native_meeting_id}/voices")
    async def label_voices(native_meeting_id: str, request: Request):
        return await meeting_api.forward(request, timeout=TRANSCRIBE_TIMEOUT_S)

    @app.delete("/meetings/voice_note/{native_meeting_id}/voices")
    async def withdraw_voices(native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.put("/meetings/voice_note/{native_meeting_id}/voices/{voice}")
    async def name_voice(native_meeting_id: str, voice: str, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/meetings/{meeting_id}", status_code=204)
    async def delete_planned_meeting(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/{platform}/{native_meeting_id}/annotate")
    async def annotate_meeting(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/{meeting_id}/annotate")
    async def annotate_meeting_by_id(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/{meeting_id}/share")
    async def mint_transcript_share_by_id(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    # Who can read this meeting, for its owner: read it, change it, take back a link or one reader.
    @app.get("/meetings/{meeting_id}/access")
    async def get_meeting_access(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.patch("/meetings/{meeting_id}/access")
    async def set_meeting_access(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/meetings/{meeting_id}/share/{grant_id}")
    async def revoke_meeting_share(meeting_id: int, grant_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/meetings/{meeting_id}/viewers/{viewer_id}")
    async def remove_meeting_viewer(meeting_id: int, viewer_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/{meeting_id}/transcript-import")
    async def import_meeting_transcript(meeting_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.get("/legal-holds")
    async def list_legal_holds(request: Request):
        return await meeting_api.forward(request)

    @app.post("/legal-holds")
    async def place_legal_hold(request: Request):
        return await meeting_api.forward(request)

    @app.delete("/legal-holds/{hold_id}")
    async def lift_legal_hold(hold_id: int, request: Request):
        return await meeting_api.forward(request)

    @app.get("/retention-policies")
    async def list_retention_policies(request: Request):
        return await meeting_api.forward(request)

    @app.put("/retention-policies/{scope}/{target}")
    async def set_retention_policy(scope: str, target: str, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/retention-policies/{scope}/{target}")
    async def remove_retention_policy(scope: str, target: str, request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/{platform}/{native_meeting_id}/share")
    async def mint_transcript_share(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.post("/meetings/{platform}/{native_meeting_id}/workspace")
    async def bind_meeting_workspace(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.get("/meetings/{platform}/{native_meeting_id}/participants")
    async def get_meeting_participants(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.put("/meetings/{platform}/{native_meeting_id}/intent")
    async def set_meeting_intent(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.patch("/meetings/{platform}/{native_meeting_id}")
    async def patch_native_meeting(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.delete("/meetings/{platform}/{native_meeting_id}")
    async def delete_native_meeting(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    # Chat inside a meeting: read it, send a line, ask whether a sent line was posted.
    @app.get("/bots/{platform}/{native_meeting_id}/chat")
    async def read_meeting_chat(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.post("/bots/{platform}/{native_meeting_id}/chat")
    async def send_meeting_chat(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.get("/bots/{platform}/{native_meeting_id}/chat/{request_id}")
    async def read_meeting_chat_send(platform: MeetingPlatform, native_meeting_id: str, request_id: str,
                                     request: Request):
        return await meeting_api.forward(request)
