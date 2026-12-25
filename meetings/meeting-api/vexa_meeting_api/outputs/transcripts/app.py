"""Puts the routes over the transcript store together, for the whole service and for the transcript service alone."""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, FastAPI

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.meeting.record import router as record, router_planned as planned
from vexa_meeting_api.meeting.record.delete import MeetingDeletion
from vexa_meeting_api.meeting.record.erase_speaker import SpeakerErase, build_router as build_speaker_erase_router
from vexa_meeting_api.meeting.retention.router import answer_held
from vexa_meeting_api.meeting.sharing import router as sharing
from vexa_meeting_api.outputs.chat import read as chat
from vexa_meeting_api.outputs.link import build_router as build_link_router, wait_for_signal
from vexa_meeting_api.outputs.transcripts import router as transcripts
from vexa_meeting_api.outputs.transcripts.obs import (
    TraceMiddleware as _DefaultTraceMiddleware, log_event as _default_log_event,
)
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore
from vexa_meeting_api.outputs.transcripts.read import TranscriptReads
from vexa_meeting_api.schedule.calendar_sync import router as calendar


def build_router(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    log_event: Callable[..., dict] = _default_log_event,
    calendar_sync_now: Optional[Callable] = None,
    calendar_sync_status: Optional[Callable] = None,
    artifact_object_deleter: Optional[Callable] = None,
    artifact_store_check: Optional[Callable] = None,
    fixture_object_deleter: Optional[Callable] = None,
    reader_email: Optional[Callable] = None,
    meeting_stopper: Optional[Callable] = None,
    meeting_deleted: Optional[Callable] = None,
    earlier_transcripts: Optional[object] = None,
    raw_capture: Optional[Callable] = None,
    speaker_erased: Optional[Callable] = None,
    recordings_store: Optional[str] = None,
    raw_capture_deleter: Optional[Callable] = None,
) -> APIRouter:
    """Every route over the transcript store, as one router.

    ``vexa_meeting_api.app.create_app`` mounts it; ``create_app`` below mounts the same one alone. The order
    decides which route answers a path that two of them match."""
    reads = TranscriptReads(store, log_event)
    deletion = MeetingDeletion(
        store, redis, log_event, artifact_object_deleter=artifact_object_deleter,
        artifact_store_check=artifact_store_check, fixture_object_deleter=fixture_object_deleter,
        meeting_stopper=meeting_stopper, meeting_deleted=meeting_deleted)
    speaker_erase = SpeakerErase(store, redis, log_event, versions=earlier_transcripts, raw_capture=raw_capture,
                                 announce=speaker_erased, recordings_store=recordings_store,
                                 delete_raw_capture=raw_capture_deleter)
    router = APIRouter()
    for part in (
        transcripts.build_router(store, redis, reads, log_event=log_event),
        wait_for_signal.build_router(store, reads, log_event=log_event),
        # The count of a person's open reads lives in the store's Redis, shared by every replica.
        build_link_router(store, getattr(store, "_redis", None), resolve_user=resolve_user_id, log_event=log_event),
        sharing.build_router(store, log_event=log_event, reader_email=reader_email),
        record.build_router(store, log_event=log_event),
        calendar.build_router(calendar_sync_now, calendar_sync_status, log_event=log_event),
        planned.build_router(store, redis, deletion, log_event=log_event),
        build_speaker_erase_router(speaker_erase),
        chat.build_router(store, log_event=log_event),
    ):
        router.include_router(part)
    router.erase_meeting = deletion.delete                              # type: ignore[attr-defined]
    router.complete_deferred_delete = deletion.complete_deferred        # type: ignore[attr-defined]
    router.complete_left_deferred = deletion.complete_left_deferred      # type: ignore[attr-defined]
    router.speaker_erase = speaker_erase                                # type: ignore[attr-defined]
    return router


def create_app(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    log_event: Callable[..., dict] = _default_log_event,
    trace_middleware: type = _DefaultTraceMiddleware,
    calendar_sync_now: Optional[Callable] = None,
    calendar_sync_status: Optional[Callable] = None,
    reader_email: Optional[Callable] = None,
) -> FastAPI:
    """Build the STANDALONE collector FastAPI app over the injected ports.

    Used by the gateway conformance harness + this module's own tests (it is no longer a
    separately-deployed service — the unified ``vexa_meeting_api.app.create_app`` mounts
    ``build_router`` instead, and exposes the one shared ``/health``). Keeping ``create_app``
    means those harnesses keep driving the SAME shipped handlers.

    ``store`` — read transcripts / list meetings / authorize subscribe / append segments.
    ``redis`` — the segment-ingestion bus (consumed by ``ingest`` / ``consume_segments``).
    ``log_event`` / ``trace_middleware`` — the lane's logevent.v1 emitter (injectable so the
    in-process conformance chain binds the gateway's shared contextvars).
    """
    app = FastAPI(title="Vexa Transcription Collector")
    # The hop: read the gateway-forwarded X-Trace-Id and bind it (logevent.v1 trace_id).
    app.add_middleware(trace_middleware)

    # --- liveness probe (gate:health): the collector process is up. No auth, no store call. ---
    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "transcription-collector"}

    answer_held(app)
    app.include_router(build_router(store, redis, log_event=log_event,
                                    calendar_sync_now=calendar_sync_now,
                                    calendar_sync_status=calendar_sync_status, reader_email=reader_email))
    return app
