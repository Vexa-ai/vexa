"""One fixed lifecycle run, recorded on the wire: what the customer's endpoint, the legacy system
target and a named system target each receive (bodies as text, in order).

``python doubles/webhook_wire_scenario.py`` prints the recording as JSON. The golden
``fixtures/webhook-wire-golden.json`` is this script's output on the source from before named
targets received ``meeting.started``; ``vexa_meeting_api/events/webhooks/system/tests/test_targets.py``
holds today's customer and legacy bodies byte-equal to it.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import sys
import time
from contextlib import contextmanager

CUSTOMER_URL = "https://customer.example/hook"
LEGACY_URL = "http://webapp:3000/api/hooks/meeting-completed"
NAMED_URL = "https://brain.example/hooks/vexa-meetings"
FROZEN_NOW = _dt.datetime(2026, 7, 29, 10, 30, 0, tzinfo=_dt.timezone.utc)


class _FrozenDatetime(_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return FROZEN_NOW if tz is not None else FROZEN_NOW.replace(tzinfo=None)


class _Response:
    def __init__(self, status_code):
        self.status_code = status_code


class Recorder:
    def __init__(self):
        self.received = []

    async def __call__(self, url, body, headers):
        self.received.append({"url": url, "body": body, "headers": dict(headers)})
        return _Response(200)

    def bodies(self, url):
        return [item["body"].decode() for item in self.received if item["url"] == url]


@contextmanager
def _frozen_clock():
    """Every envelope timestamp the lifecycle path stamps itself comes from one fixed instant."""
    import vexa_meeting_api.bots.lifecycle.sink as sink
    import vexa_meeting_api.bots.lifecycle.callbacks.announce as announce
    import vexa_meeting_api.bots.lifecycle.status_webhook as webhook

    saved = [(module, module.datetime) for module in (sink, announce, webhook)
             if hasattr(module, "datetime")]
    for module, _ in saved:
        module.datetime = _FrozenDatetime
    try:
        yield
    finally:
        for module, original in saved:
            module.datetime = original


def run_scenario() -> dict:
    from fastapi.testclient import TestClient

    from vexa_meeting_api import create_app
    from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
    from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
    from vexa_meeting_api.events.webhooks import WebhookSink

    recorder = Recorder()
    repo = InMemoryMeetingRepo()
    runs = (
        ("wire-completed", "sess-wire-completed", (
            {"status": "joining", "timestamp": "2026-07-29T10:00:00.000Z"},
            {"status": "active", "timestamp": "2026-07-29T10:01:00.000Z"},
            {"status": "completed", "timestamp": "2026-07-29T10:12:00.000Z",
             "completion_reason": "stopped"},
        )),
        ("wire-failed", "sess-wire-failed", (
            {"status": "joining", "timestamp": "2026-07-29T10:00:00.000Z"},
            {"status": "active", "timestamp": "2026-07-29T10:01:00.000Z"},
            {"status": "failed", "timestamp": "2026-07-29T10:05:00.000Z",
             "reason": "browser crashed"},
        )),
        # provider frozen at spawn, so service_provenance (bot_outcome included) resolves
        ("wire-provenance", "sess-wire-provenance", (
            {"status": "joining", "timestamp": "2026-07-29T10:00:00.000Z"},
            {"status": "active", "timestamp": "2026-07-29T10:01:00.000Z"},
            {"status": "completed", "timestamp": "2026-07-29T10:12:00.000Z",
             "completion_reason": "left_alone"},
        )),
    )
    for native_id, session_uid, _ in runs:
        meeting = asyncio.run(repo.create_meeting(
            user_id=17, platform="google_meet", native_meeting_id=native_id,
            data={
                "webhook_url": CUSTOMER_URL,
                "webhook_secret": "customer-secret",
                "webhook_events": {
                    "meeting.status_change": True, "meeting.started": True,
                    "meeting.completed": True, "bot.failed": True,
                },
                "transcription_language": {
                    "language": "de", "allowed_languages": ["de", "en"], "source": "meeting",
                },
                "bot_name": "Notes for Ada Lovelace",
                **({"transcription_provider": "vexa"} if native_id == "wire-provenance" else {}),
            },
        ))
        asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid=session_uid))
    app = create_app(
        open_callbacks=True,
        meeting_repo=repo,
        webhook_sink=WebhookSink(recorder, resolver=lambda _host: ["93.184.216.34"]),
        system_webhook_sink=SystemWebhookFanout([
            SystemWebhookSink(url=LEGACY_URL, secret="legacy-secret", transport=recorder,
                              allow_private_http=True),
            SystemWebhookSink(name="brain", url=NAMED_URL, secret="named-secret",
                              transport=recorder),
        ]),
    )
    statuses = []
    # One loop for the whole run (the context manager), so a send the callback does not wait
    # for (meeting.started to a named target) has finished before the bodies are read.
    with _frozen_clock(), TestClient(app) as client:
        for _, session_uid, events in runs:
            for event in events:
                response = client.post(
                    "/bots/internal/callback/lifecycle",
                    json={"connection_id": session_uid, **event},
                )
                statuses.append(response.status_code)
        pending = getattr(app.state, "system_started_sends", None)
        deadline = time.monotonic() + 5
        while pending and time.monotonic() < deadline:
            time.sleep(0.01)
    return {
        "statuses": statuses,
        "customer": recorder.bodies(CUSTOMER_URL),
        "legacy": recorder.bodies(LEGACY_URL),
        "named": recorder.bodies(NAMED_URL),
    }


if __name__ == "__main__":
    json.dump(run_scenario(), sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
