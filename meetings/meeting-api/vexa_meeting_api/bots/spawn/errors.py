"""Why a bot was not started, one class per answer the route gives. Those of the runtime are in `bots/workloads`."""
from __future__ import annotations

from typing import Optional


class MaxBotsExceeded(Exception):
    """meeting-api's OWN per-user concurrency pre-check rejected the spawn (P3e) — HTTP 429.

    Raised BEFORE the runtime call when the user already has ``max_concurrent`` ACTIVE bots
    (excluding infra ``browser_session``). Distinct from ``QuotaExceeded`` (the kernel's backstop),
    but both map to 429 at the route."""

    def __init__(self, user_id: int, cap: int):
        self.user_id = user_id
        self.cap = cap
        super().__init__(f"User has reached the maximum concurrent bot limit ({cap}).")


#: What a caller is told of it. The exception's own text names the settings, for the operator's log and boot.
AUTH_SESSION_SENTENCE = ("Signed-in bots are not set up correctly on this server. Whoever runs this server has to "
                         "fix it.")


class AuthSessionNotConfigured(Exception):
    """``BOT_AUTHENTICATED=true`` without a complete userdata store config — HTTP 503.

    Authenticated mode is a deployment property: the knob demands ``BOT_USERDATA_S3_PATH`` +
    ``BOT_S3_ENDPOINT`` + ``BOT_S3_BUCKET`` (scoped credentials via ``BOT_S3_ACCESS_KEY`` /
    ``BOT_S3_SECRET_KEY``). A spawn is refused loud BEFORE any DB write — never a bot that
    silently joins anonymous when the operator configured signed-in."""


class ChatConsentRefused(Exception):
    """``chat_notice``, ``chat_stop_words`` or an option beside them, for a bot whose signed-in image cannot carry
    them out — HTTP 422.

    A caller must not believe the room was told. Raised before anything is written."""

    def __init__(self) -> None:
        super().__init__(
            "chat_notice and chat_stop_words, and chat_notice_first and chat_leave_out_words with them, are not "
            "available for a bot that joins signed in on this server; "
            "leave them out, or ask for a guest bot with bot_account \"none\" where the server allows one")


class ParticipantAudioRefused(Exception):
    """``participant_audio`` where the bot cannot send it, or with no saved address — HTTP 422. Raised before
    anything is written: a caller must not wait for sound that never comes."""


class ParticipantAudioUnknown(Exception):
    """``participant_audio`` while the saved address cannot be read — HTTP 503, retry."""

    def __init__(self) -> None:
        super().__init__("participant_audio: the saved address could not be read just now; try again")


class AuthSessionBusy(Exception):
    """A second concurrent authenticated spawn against the SAME stored session — HTTP 409.

    Names the conflicting meeting so the operator can wait for or stop it. One identity,
    one writer: serializing spawns per ``userdata_s3_path`` protects both the account's
    risk posture (one cookie jar live from one place) and write-back integrity."""

    def __init__(self, conflicting_meeting_id: int, userdata_s3_path: str):
        self.conflicting_meeting_id = conflicting_meeting_id
        self.userdata_s3_path = userdata_s3_path
        super().__init__(
            f"authenticated session '{userdata_s3_path}' is in use by active meeting "
            f"{conflicting_meeting_id} — one stored session runs one bot at a time"
        )


#: Why a bot that should transcribe was not started, as its caller is told. What is wrong with a configured
#: backend (its kind and status) is the operator's: the log has it, the answer does not.
_NOT_STARTED = "The bot was not started: {} on this server. Whoever runs this server has to fix it."
TRANSCRIPTION_NOT_SET_UP = _NOT_STARTED.format("transcription is not set up")
TRANSCRIPTION_NOT_WORKING = _NOT_STARTED.format("transcription is not working")


class TranscriptionNotConfigured(Exception):
    """``transcribe_enabled`` and no working transcription backend — HTTP 503 with a fixed sentence."""

    def __init__(self, kind: str = "not_configured"):
        self.kind = kind
        super().__init__(TRANSCRIPTION_NOT_SET_UP if kind == "not_configured" else TRANSCRIPTION_NOT_WORKING)


class SavedTranscriptionNotWorking(TranscriptionNotConfigured):
    """The transcription endpoint the person saved in Settings failed its test. It is theirs to fix, so the
    sentence says what is wrong; never the URL or the token."""

    def __init__(self, reason: str, status: Optional[int] = None):
        self.kind = "saved_endpoint"
        code = f" (HTTP {status})" if status else ""
        Exception.__init__(self, f"The bot was not started: your saved transcription endpoint is not "
                                 f"working: {reason}{code}. Fix it in Settings (PUT /user/transcription).")


# ── shared row-shaping helpers (here, not in adapters, so the in-memory fakes reuse the
#    EXACT same code without importing the SQLAlchemy adapters module) ─────────────────

def stopped_reopen_detail(meeting_id) -> str:
    """The 409 a ``continue_meeting`` against a USER-STOPPED row answers with.

    Outward-facing, so it names the working path and nothing else: a stopped meeting is finished,
    and a new run is a new ``POST /bots``."""
    return (
        f"meeting {meeting_id} was stopped by the user and cannot be continued — "
        f"POST /bots again (without continue_meeting) to start a new bot"
    )


class MeetingStopped(Exception):
    """The user's STOP applies to this meeting, so no bot may be started on it → HTTP 409.

    Two spawn paths raise it, both from the same rule (an explicit stop is final: it stops the bot
    and no new bot is started on the meeting):

      * **the spawn fence** — a DELETE landed while this very spawn was in flight
        (row 90008): DELETE 0.4s after POST answered 200 and flagged the row, then the workload was
        created and the bot joined, because the stop's direct teardown targeted a workload that did
        not exist yet and the leave command was published before the bot could subscribe.
      * **``continue_meeting``** — reopening a row the user STOPPED would resurrect exactly the run
        they ended (a continue resurrected 90008 to ``requested`` with ``stop_requested`` still true).

    A stopped meeting is not a broken one: a fresh ``POST /bots`` (without ``continue_meeting``)
    starts a new run on a new row, and that is the documented path. The detail string says so."""


class StartsBusy(Exception):
    """The account's starts could not be counted in time: another one holds the lock → HTTP 503, retry."""


class DuplicateMeeting(Exception):
    """The user already has an active/requested meeting for (platform, native_id) → HTTP 409.

    Raised by ``MeetingRepo.create_meeting_guarded`` (the atomic dedup) — either because the in-txn
    dedup query found an active row, or because the unique partial index on active rows rejected the
    concurrent insert (the DB-level backstop). Re-exported from ``service`` for the router's mapping."""


class RoomStillLeaving(DuplicateMeeting):
    """The account's bot for this room is still leaving it (``stopping``) → HTTP 409 with ``Retry-After``.
    The room is free for a new start once that bot has left, so the caller asks again after the wait."""

    #: The seconds a caller is told to wait. A bot usually leaves within it; one that does not is answered again.
    RETRY_AFTER_S = 10

    def __init__(self, platform: str, native_meeting_id: str):
        super().__init__(f"The bot of your earlier meeting for {platform}/{native_meeting_id} is still leaving; "
                         f"retry in {self.RETRY_AFTER_S} seconds")
