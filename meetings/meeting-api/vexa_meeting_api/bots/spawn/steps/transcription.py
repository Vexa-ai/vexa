"""Where the bot sends audio to be transcribed, and in which language.

Both are settled before any row is written: a start refused for transcription leaves nothing behind.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from vexa_meeting_api.bots import transcription_language as tlang
from vexa_meeting_api.bots.spawn import saved_stt_probe
from vexa_meeting_api.bots.spawn.errors import SavedTranscriptionNotWorking, TranscriptionNotConfigured
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.machinery.infra.declared_settings import START_REFUSING_KINDS, cached_probe_verdict
from vexa_meeting_api.machinery.infra.logs import log_event

# An older verdict that the start would pass says nothing. A start-refusing one stands until a newer check
# replaces it: while it stands, /health checks again within three minutes.
STT_VERDICT_MAX_AGE_S = 60.0


@dataclass(frozen=True)
class TranscriptionBackend:
    url: Optional[str]
    token: Optional[str]
    model: Optional[str]
    provider: Optional[str]   # "vexa", "customer", "none" when not transcribing, None when unknown
    owner: Optional[str]      # "customer" for a customer's own backend from Settings, else None


async def transcription_backend(configured: dict, *, transcribe: bool, user_id: int) -> TranscriptionBackend:
    """The backend this bot transcribes with: ``configured`` (from Settings), else the deployment's.

    Raises ``TranscriptionNotConfigured`` when a transcript is asked for and there is no backend, or
    the deployment's is known to be misconfigured, and ``SavedTranscriptionNotWorking`` when the
    person's own saved endpoint fails its check.
    """
    backend = _resolve(configured, transcribe)
    if transcribe:
        if not backend.url:
            raise TranscriptionNotConfigured("not_configured")
        if not configured.get("url"):
            _refuse_misconfigured_deployment(user_id)
        if configured.get("provider") == "customer" and saved_stt_probe.enabled():
            await _refuse_failing_saved_endpoint(configured, user_id)
    return backend


def _resolve(configured: dict, transcribe: bool) -> TranscriptionBackend:
    """A Settings backend replaces the deployment's token and model too, also when it names none: those
    belong to the deployment's endpoint. One with no stated provider stays unknown (a mixed-version
    identity leaves it out): a guess could charge an unknown service as Vexa's."""
    if configured.get("url"):
        stated = configured.get("provider")
        return TranscriptionBackend(
            url=configured["url"],
            token=configured.get("token") or None,
            model=configured.get("model") or None,
            provider="none" if not transcribe else stated if stated in ("vexa", "customer") else None,
            owner="customer" if stated == "customer" else None,
        )
    url = os.getenv("TRANSCRIPTION_SERVICE_URL") or None
    return TranscriptionBackend(
        url=url,
        token=os.getenv("TRANSCRIPTION_SERVICE_TOKEN") or None,
        model=os.getenv("TRANSCRIPTION_MODEL") or None,
        provider="none" if not transcribe else "vexa" if url else None,
        owner=None,
    )


def _refuse_misconfigured_deployment(user_id: int) -> None:
    """The deployment's backend is set but its check found a rejected token or a wrong address: a bot
    would join, capture and transcribe nothing.

    Only the cached verdict is read (no probe runs during a start), and only a config fault refuses: an
    endpoint that is down may come back, a wrong address does not. A redirect refuses nothing either: it
    can be a maintenance page.
    """
    verdict = cached_probe_verdict("stt", max_age_s=STT_VERDICT_MAX_AGE_S)
    if verdict is not None and verdict.get("kind") in START_REFUSING_KINDS:
        log_event(
            "bot_spawn_stt_backend_unhealthy", audience="user", level="warning",
            span="bots.create", user_id=user_id,
            fields={"kind": verdict["kind"], "status": verdict.get("status")},
        )
        raise TranscriptionNotConfigured(verdict["kind"])


async def _refuse_failing_saved_endpoint(configured: dict, user_id: int) -> None:
    """A person's saved endpoint is judged by its own probe (``VEXA_CHECK_SAVED_STT``). A config fault or
    an internal address refuses; an unreachable one does not. The address and the token reach neither
    the answer nor the log."""
    saved = await saved_stt_probe.verdict(configured["url"], configured.get("token") or "",
                                            configured.get("model"))
    if saved["kind"] in saved_stt_probe.FAULT_KINDS:
        log_event(
            "bot_spawn_saved_stt_endpoint_unhealthy", audience="user", level="warning",
            span="bots.create", user_id=user_id,
            fields={"kind": saved["kind"], "status": saved["status"]},
        )
        raise SavedTranscriptionNotWorking(saved_stt_probe.reason(saved["kind"]), saved["status"])


async def transcription_language(repo: MeetingRepo, bot_context: dict, asked: Optional[dict], *,
                                 user_id: int) -> dict:
    """The language setting the bot runs with, and which tier chose it: this request (``asked``), the
    person's default, their recent meetings (``VEXA_LANGUAGE_HISTORY_TIER``), the deployment's, then auto.

    A person or history tier that cannot be read is logged and skipped; only the request's own refuses.
    """
    try:
        of_person = tlang.user_tier(bot_context)
    except tlang.LanguageRefused as e:
        of_person = None
        log_event("bot_spawn_user_language_unreadable", audience="system", level="warning",
                  span="bots.create", user_id=user_id, fields={"reason": str(e)})
    of_history = None
    if asked is None and of_person is None and tlang.history_tier_enabled():
        of_history = await _spoken_before(repo, user_id)
    return tlang.resolve(asked, of_person, tlang.deployment_tier(), of_history)


async def _spoken_before(repo: MeetingRepo, user_id: int) -> Optional[dict]:
    recent = getattr(repo, "recent_transcript_languages", None)
    if recent is None:
        return None
    try:
        return tlang.history_tier(await recent(user_id))
    except Exception as e:  # noqa: BLE001
        log_event("bot_spawn_language_history_unreadable", audience="system", level="warning",
                  span="bots.create", user_id=user_id, fields={"reason": type(e).__name__})
        return None
