"""Boot-frozen operator callbacks for service facts (terminal; plus the start and the pre-active
statuses, for named targets).

Customer webhook destinations are untrusted input and remain behind the SSRF
guard. This adapter is configured only by the deployment operator, freezes its
destinations at boot and may explicitly opt into private HTTP for an in-cluster
service. Meeting/user payloads never select or alter a destination.

There is one legacy target (``VEXA_SYSTEM_WEBHOOK_URL`` + ``_SECRET``, unchanged
keys, queues and wire bytes) and an optional list of further named targets
(``VEXA_SYSTEM_WEBHOOK_TARGETS`` + ``VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS``). Every
target has its own secret, its own timeout, and its own retry, processing and
dead-letter lists, and targets are delivered and drained concurrently, so one
failing or slow target never delays or drops delivery to another.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
from datetime import datetime
from ipaddress import ip_address
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlsplit

from vexa_meeting_api.events.webhooks.delivery import DeliveryResult, Transport, _deliver_signed
from vexa_meeting_api.events.webhooks.retry import RetryQueue, drain_retry_queue

SYSTEM_RETRY_QUEUE_KEY = "webhook:system:retry_queue"
SYSTEM_PROCESSING_KEY = "webhook:system:retry_processing"
SYSTEM_DEAD_LETTER_KEY = "webhook:system:dead_letter"
_TERMINAL_EVENTS = frozenset({"meeting.completed", "bot.failed"})
# A NAMED target also receives the one non-terminal fact "the meeting is running" (ACTIVE), through
# the same allow-listed projection. The legacy default target stays terminal-only, as it always was.
# It also receives ``meeting.status_change`` for EVERY status the meeting moves to: requested (POST /bots), the
# lifecycle FSM's joining, awaiting_admission, active, needs_help, completed, failed, and stopping
# (a user stop of a live bot), and deleted (the owner deleted the meeting: its transcript and recordings
# are gone, so a listening system takes it off their list). A status_change naming any
# other value is suppressed.
STATUS_CHANGE_STATUSES = frozenset({
    "requested", "joining", "awaiting_admission", "active", "needs_help", "stopping",
    "completed", "failed", "deleted",
})
PRE_ACTIVE_STATUSES = frozenset({"requested", "joining", "awaiting_admission"})
_NAMED_TARGET_EVENTS = _TERMINAL_EVENTS | {"meeting.started", "meeting.status_change"}
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DEFAULT_TARGET_NAME = "default"
_TARGET_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
_TARGET_KEYS = frozenset({"name", "url", "allow_private_http", "timeout_s"})


# What a NAMED target (VEXA_SYSTEM_WEBHOOK_TARGETS) may receive. Everything else is dropped:
# meeting.data in particular carries share-grant hashes, browser-session paths, viewer emails,
# calendar invites, bot logs and screenshot pointers, none of which a ledger needs. The legacy
# default target keeps the full body it has always had (the web app's contract).
MINIMAL_ENVELOPE_FIELDS = ("event_id", "event_type", "api_version", "created_at")
MINIMAL_MEETING_FIELDS = (
    "id",
    "user_id",
    "platform",
    "native_meeting_id",
    "status",
    "start_time",
    "end_time",
    "billing_treatment",
)
MINIMAL_PROVENANCE_FIELDS = (
    "bot_admitted_at",
    "bot_departed_at",
    "transcription_provider",
    "transcription_outcome",
    "lifecycle_contract_version",
)
# Six further non-personal facts, each behind its own typed guard (a value of the wrong type or
# outside the closed vocabulary becomes null, never passed through):
#   meeting.created_at             ISO-8601 timestamp
#   meeting.completion_reason      lifecycle.v1 CompletionReason value, or start_failed
#   meeting.failure_stage          lifecycle.v1 FailureStage value
#   meeting.segments_captured      non-negative integer (from meeting.data.segments_captured)
#   meeting.transcription_language one language code (from meeting.data.transcription_language,
#                                  a {language, allowed_languages, source} block: the code only)
#   service_provenance.bot_outcome served | failed | never_admitted
# The vocabularies are literal here (this module must not import the lifecycle package); a test
# holds them equal to the lifecycle enums.
MINIMAL_MEETING_GUARDED_FIELDS = (
    "created_at",
    "completion_reason",
    "failure_stage",
    "segments_captured",
    "transcription_language",
)
MINIMAL_PROVENANCE_GUARDED_FIELDS = ("bot_outcome",)
COMPLETION_REASONS = frozenset({
    "stopped", "left_alone", "startup_alone", "evicted", "awaiting_admission_timeout",
    "awaiting_admission_rejected", "platform_join_refused", "join_failure",
    "auth_session_missing", "meeting_not_found", "validation_error", "max_bot_time_exceeded",
    # not in the enum: fail_meeting writes it straight to data.completion_reason when a
    # workload is dead on arrival (lifecycle/occurrence.py START_FAILED)
    "start_failed",
})
FAILURE_STAGES = frozenset({"requested", "joining", "awaiting_admission", "active"})
BOT_OUTCOMES = frozenset({"never_admitted", "failed", "served"})
_LANGUAGE_CODE = re.compile(r"[a-z]{2,3}")


def _scalar(value: Any) -> Any:
    """Keep only a plain scalar; anything structured is dropped, never passed through."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return None


def _one_of(value: Any, allowed: frozenset) -> Optional[str]:
    """A string from a closed vocabulary, or null."""
    return value if isinstance(value, str) and value in allowed else None


def _timestamp(value: Any) -> Optional[str]:
    """An ISO-8601 timestamp string, or null (free text never passes)."""
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return value


def _count(value: Any) -> Optional[int]:
    """A non-negative integer, or null."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _language_code(value: Any) -> Optional[str]:
    """ONE language code out of the stored language block (or a bare code); the allowed list
    and the source are dropped. Null when unset (automatic) or not a code."""
    if isinstance(value, dict):
        value = value.get("language")
    if isinstance(value, str) and _LANGUAGE_CODE.fullmatch(value):
        return value
    return None


def minimal_terminal_envelope(envelope: dict) -> dict:
    """Project a webhook.v1 envelope (terminal, meeting.started, or a pre-active
    meeting.status_change) onto the named-target allow-list.

    Same envelope shape and the same ``event_id``; ``data`` holds only ``meeting`` with the
    allow-listed fields and an allow-listed ``service_provenance`` (null when unresolved).
    """
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    meeting = data.get("meeting") if isinstance(data.get("meeting"), dict) else {}
    provenance = meeting.get("service_provenance")
    projected_meeting = {key: _scalar(meeting.get(key)) for key in MINIMAL_MEETING_FIELDS}
    if projected_meeting["billing_treatment"] is None:
        # The full body keeps the admission record where it always was (meeting.data
        # .service_authority); only this one value is lifted out of it for a named target.
        meeting_data = meeting.get("data") if isinstance(meeting.get("data"), dict) else {}
        authority = meeting_data.get("service_authority")
        if isinstance(authority, dict):
            projected_meeting["billing_treatment"] = _scalar(authority.get("billing_treatment"))
    meeting_data = meeting.get("data") if isinstance(meeting.get("data"), dict) else {}
    projected_meeting["created_at"] = _timestamp(meeting.get("created_at"))
    projected_meeting["completion_reason"] = _one_of(
        meeting.get("completion_reason"), COMPLETION_REASONS,
    )
    projected_meeting["failure_stage"] = _one_of(meeting.get("failure_stage"), FAILURE_STAGES)
    # These two live in meeting.data on a full body and at meeting level on a body that is
    # already projected (a retry re-projects its stored entry): projecting twice changes nothing.
    projected_meeting["segments_captured"] = _count(
        meeting_data.get("segments_captured", meeting.get("segments_captured")),
    )
    projected_meeting["transcription_language"] = _language_code(
        meeting_data.get("transcription_language", meeting.get("transcription_language")),
    )
    if isinstance(provenance, dict):
        projected_provenance = {
            key: _scalar(provenance.get(key)) for key in MINIMAL_PROVENANCE_FIELDS
        }
        projected_provenance["bot_outcome"] = _one_of(provenance.get("bot_outcome"), BOT_OUTCOMES)
        projected_meeting["service_provenance"] = projected_provenance
    else:
        projected_meeting["service_provenance"] = None
    projected = {key: _scalar(envelope.get(key)) for key in MINIMAL_ENVELOPE_FIELDS}
    projected["data"] = {"meeting": projected_meeting}
    return projected


def _meeting_status(envelope: dict) -> Optional[str]:
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    meeting = data.get("meeting") if isinstance(data.get("meeting"), dict) else {}
    status = meeting.get("status")
    return status if isinstance(status, str) else None


def system_queue_keys(name: str = DEFAULT_TARGET_NAME) -> tuple[str, str, str]:
    """Return ``(retry, processing, dead_letter)`` Redis keys for one target.

    The legacy target keeps today's keys exactly, so entries already queued on
    a running deployment are drained by the same code after an upgrade.
    """
    if name == DEFAULT_TARGET_NAME:
        return (
            SYSTEM_RETRY_QUEUE_KEY,
            SYSTEM_PROCESSING_KEY,
            SYSTEM_DEAD_LETTER_KEY,
        )
    return (
        f"webhook:system:{name}:retry_queue",
        f"webhook:system:{name}:retry_processing",
        f"webhook:system:{name}:dead_letter",
    )


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _is_private_http_target(hostname: str) -> bool:
    """Return whether plaintext HTTP is explicitly limited to a local target."""
    host = hostname.lower()
    try:
        address = ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        return address.is_private or address.is_loopback or address.is_link_local

    if host == "localhost" or host.endswith(".localhost"):
        return True

    labels = host.split(".")
    if not all(_DNS_LABEL.fullmatch(label) for label in labels):
        return False
    if len(labels) == 1:
        return True
    return host.endswith(".svc") or host.endswith(".svc.cluster.local")


class SystemWebhookSink:
    """Signed delivery to one deployment-owned terminal callback."""

    configured = True

    def __init__(
        self,
        *,
        url: str,
        secret: str,
        transport: Transport,
        redis: Any = None,
        allow_private_http: bool = False,
        name: str = DEFAULT_TARGET_NAME,
    ):
        if name != DEFAULT_TARGET_NAME and not _TARGET_NAME.fullmatch(name):
            raise ValueError(
                "system webhook target name must match [a-z][a-z0-9-]{0,31}",
            )
        parsed = urlsplit(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("system webhook URL must be absolute HTTP(S)")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "system webhook URL cannot contain credentials, query or fragment",
            )
        if parsed.scheme == "http":
            if not allow_private_http:
                raise ValueError(
                    "system webhook private HTTP requires explicit operator opt-in",
                )
            if not _is_private_http_target(parsed.hostname):
                raise ValueError(
                    "system webhook HTTP target must be loopback, private IP or "
                    "an explicit in-cluster service name",
                )
        if not secret.strip():
            raise ValueError("system webhook secret is required")

        self.name = name
        # Only the legacy target receives the full body. A named target always gets the
        # allow-listed projection; there is deliberately no setting that widens it.
        self.full_body = name == DEFAULT_TARGET_NAME
        # The events this target takes. Callers ask before building a delivery, so a
        # legacy-only deployment makes exactly the calls it always made.
        self.event_types = _TERMINAL_EVENTS if self.full_body else _NAMED_TARGET_EVENTS
        self.url = url.strip()
        self.secret = secret.strip()
        self.transport = transport
        (
            self.retry_key,
            self.processing_key,
            self.dead_letter_key,
        ) = system_queue_keys(name)
        self.queue = (
            RetryQueue(redis, key=self.retry_key)
            if redis is not None
            else None
        )
        self._redis = redis

    def takes(self, envelope: dict) -> bool:
        """Whether this target receives ``envelope`` (by event type, and for a status_change by
        the status it moved to: a pre-active one only)."""
        event_type = envelope.get("event_type")
        if event_type not in self.event_types:
            return False
        if event_type == "meeting.status_change":
            return _meeting_status(envelope) in STATUS_CHANGE_STATUSES
        return True

    async def deliver(
        self,
        envelope: dict,
        *,
        label: str = "",
    ) -> DeliveryResult:
        if not self.takes(envelope):
            return DeliveryResult(status="suppressed")
        return await _deliver_signed(
            transport=self.transport,
            queue=self.queue,
            url=self.url,
            # The projection is also what a retry re-sends: the queue never holds more.
            envelope=envelope if self.full_body else minimal_terminal_envelope(envelope),
            webhook_secret=self.secret,
            label=label,
            metadata={"scope": "operator-system"},
        )

    async def retry_depth(self) -> int:
        if self.queue is None:
            return 0
        return await self.queue.depth()

    async def drain(self, *, now: Optional[float] = None) -> int:
        if self._redis is None:
            return 0
        return await drain_retry_queue(
            self._redis,
            self.transport,
            now=now,
            # A named target re-projects every stored entry before it is sent, re-queued or
            # dead-lettered, so nothing queued by an older build can leak through a retry.
            payload_filter=None if self.full_body else minimal_terminal_envelope,
            key=self.retry_key,
            processing_key=self.processing_key,
            dead_letter_key=self.dead_letter_key,
        )


class SystemWebhookFanout:
    """Several independent operator targets behind the one sink interface.

    ``deliver`` returns one ``(target name, DeliveryResult)`` pair per target.
    Targets run concurrently and each failure is contained to its own pair:
    a target that raises, times out or queues never changes what another
    target receives, when it receives it, or which queue it retries from.
    """

    configured = True

    def __init__(self, sinks: list[SystemWebhookSink]):
        if not sinks:
            raise ValueError("system webhook fanout needs at least one target")
        names = [sink.name for sink in sinks]
        if len(set(names)) != len(names):
            raise ValueError("system webhook target names must be unique")
        self.sinks = tuple(sinks)
        self.event_types = frozenset().union(*(sink.event_types for sink in sinks))

    def takes(self, envelope: dict) -> bool:
        return any(sink.takes(envelope) for sink in self.sinks)

    async def _deliver_one(
        self,
        sink: SystemWebhookSink,
        envelope: dict,
        label: str,
    ) -> tuple[str, DeliveryResult]:
        try:
            return sink.name, await sink.deliver(envelope, label=label)
        except Exception as exc:  # noqa: BLE001 — contain one target's fault
            return sink.name, DeliveryResult(
                status="failed",
                error=type(exc).__name__,
            )

    async def deliver(
        self,
        envelope: dict,
        *,
        label: str = "",
    ) -> list[tuple[str, DeliveryResult]]:
        return list(
            await asyncio.gather(
                *(self._deliver_one(sink, envelope, label) for sink in self.sinks),
            ),
        )

    async def retry_depth(self) -> int:
        depths = await asyncio.gather(*(sink.retry_depth() for sink in self.sinks))
        return sum(depths)

    async def drain(self, *, now: Optional[float] = None) -> int:
        results = await asyncio.gather(
            *(sink.drain(now=now) for sink in self.sinks),
            return_exceptions=True,
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        processed = sum(r for r in results if not isinstance(r, BaseException))
        if errors:
            # Every other target has drained already; surface the first fault
            # to the worker's guard so it is logged, not swallowed.
            raise errors[0]
        return processed


# Every system send that runs on its own task (requested, each status_change, stopping, a failure,
# meeting.started) is held here until it ends, so the process can drain them at shutdown
# (a deploy must not drop a send in flight).
_IN_FLIGHT: set = set()


def track_send(task: "asyncio.Future") -> "asyncio.Future":
    _IN_FLIGHT.add(task)
    task.add_done_callback(_IN_FLIGHT.discard)
    return task


async def drain_system_sends(timeout: float = 5.0) -> int:
    """Wait up to ``timeout`` s for the in-flight system sends; returns how many were still running
    when the time ran out (those are cancelled with the loop, as before)."""
    pending = [t for t in _IN_FLIGHT if not t.done()]
    if not pending:
        return 0
    _done, still = await asyncio.wait(pending, timeout=timeout)
    return len(still)


async def deliver_pre_active(
    sink: "SystemWebhookSink | SystemWebhookFanout",
    envelope: dict,
    *,
    label: str,
    meeting_id: Any,
    span: str,
) -> None:
    """Send one pre-active ``meeting.status_change`` to the system target(s) and log each outcome.

    Called as its own task: nothing on the bot's path (the POST /bots answer, the lifecycle
    callback, the live status) waits for it. Every fault is contained here and logged; a send a
    target refuses is retried from that target's own queue, like every other system event.
    """
    from vexa_meeting_api.machinery.infra.logs import log_event

    try:
        outcome = await sink.deliver(envelope, label=label)
        results = (
            outcome if isinstance(outcome, list)
            else [(getattr(sink, "name", DEFAULT_TARGET_NAME), outcome)]
        )
        for target_name, result in results:
            if result is None or result.status == "suppressed":
                continue
            log_event(
                "system_webhook_delivery",
                audience="system",
                level="info" if result.status == "delivered" else "warning",
                span=span,
                meeting_id=meeting_id,
                fields={
                    "outcome": result.status,
                    "event_type": envelope.get("event_type"),
                    "meeting_status": _meeting_status(envelope),
                    "status_code": result.status_code,
                    "target": target_name,
                },
            )
    except Exception as e:  # noqa: BLE001 — a pre-active fact never fails the bot's path
        log_event(
            "system_webhook_delivery_failed",
            audience="system",
            level="warning",
            span=span,
            meeting_id=meeting_id,
            fields={"error_type": type(e).__name__},
        )


def system_target_sinks(
    sink: SystemWebhookSink | SystemWebhookFanout | None,
) -> list[SystemWebhookSink]:
    """The individual targets behind a configured system sink (empty when none)."""
    if sink is None:
        return []
    if isinstance(sink, SystemWebhookFanout):
        return list(sink.sinks)
    return [sink]


async def run_system_drain_loop(
    sink: SystemWebhookSink,
    *,
    interval: float,
    guard: Optional[Callable[[str, Callable[[], Awaitable[Any]]], Awaitable[Any]]] = None,
    on_error: Optional[Callable[[SystemWebhookSink], None]] = None,
) -> None:
    """Drain ONE target's retry queue forever, on its own clock.

    Each target runs its own loop, so a target whose sweep is slow (a dead endpoint costs a full
    timeout per due entry) never delays another target's retries, nor the customer webhook queue.
    ``guard`` is the cross-replica single-flight wrapper, keyed per target.
    """
    while True:
        try:
            if guard is None:
                await sink.drain()
            else:
                await guard(f"system-webhook-drain:{sink.name}", sink.drain)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — one failed sweep never ends the loop
            if on_error is not None:
                on_error(sink)
        await asyncio.sleep(interval)


_TIMEOUT_ERROR = "must be a finite number greater than 0 and at most 60"


def _timeout(value: Any, field: str) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{field} {_TIMEOUT_ERROR}") from exc
    if isinstance(value, bool) or not math.isfinite(timeout) or timeout <= 0 or timeout > 60:
        raise RuntimeError(f"{field} {_TIMEOUT_ERROR}")
    return timeout


def _httpx_transport(timeout: float) -> Transport:
    import httpx

    async def transport(url: str, body: bytes, headers: dict):
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(url, content=body, headers=headers)

    return transport


def _extra_targets_from_env() -> list[dict]:
    """Parse the named targets and their secrets. Errors never echo a secret."""
    raw_targets = (os.getenv("VEXA_SYSTEM_WEBHOOK_TARGETS") or "").strip()
    raw_secrets = (os.getenv("VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS") or "").strip()
    if not raw_targets and not raw_secrets:
        return []
    if not raw_targets or not raw_secrets:
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_TARGETS and VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS "
            "must be configured together",
        )
    try:
        targets = json.loads(raw_targets)
    except ValueError as exc:
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_TARGETS must be a JSON list of targets",
        ) from exc
    try:
        secrets = json.loads(raw_secrets)
    except ValueError:
        # `from None`: the decoder's message quotes the input, which is secret.
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS must be a JSON object of "
            "target name to secret",
        ) from None
    if not isinstance(targets, list) or not targets:
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_TARGETS must be a non-empty JSON list",
        )
    if not isinstance(secrets, dict) or not all(
        isinstance(value, str) and value.strip() for value in secrets.values()
    ):
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS must map each target name to "
            "a non-empty secret",
        )

    parsed: list[dict] = []
    for target in targets:
        if not isinstance(target, dict):
            raise RuntimeError("each system webhook target must be an object")
        unknown = set(target) - _TARGET_KEYS
        if unknown:
            raise RuntimeError(
                "system webhook target has unknown field(s): "
                + ",".join(sorted(unknown)),
            )
        name = target.get("name")
        if not isinstance(name, str) or not _TARGET_NAME.fullmatch(name):
            raise RuntimeError(
                "system webhook target name must match [a-z][a-z0-9-]{0,31}",
            )
        if name == DEFAULT_TARGET_NAME:
            raise RuntimeError(
                "system webhook target name 'default' is reserved for "
                "VEXA_SYSTEM_WEBHOOK_URL",
            )
        url = target.get("url")
        if not isinstance(url, str) or not url.strip():
            raise RuntimeError(f"system webhook target {name} needs a url")
        allow_private_http = target.get("allow_private_http", False)
        if not isinstance(allow_private_http, bool):
            raise RuntimeError(
                f"system webhook target {name} allow_private_http must be boolean",
            )
        timeout = target.get("timeout_s")
        parsed.append({
            "name": name,
            "url": url,
            "allow_private_http": allow_private_http,
            "timeout_s": (
                None
                if timeout is None
                else _timeout(timeout, f"system webhook target {name} timeout_s")
            ),
        })

    names = [target["name"] for target in parsed]
    if len(set(names)) != len(names):
        raise RuntimeError("system webhook target names must be unique")
    if set(secrets) != set(names):
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS must name exactly the "
            "targets in VEXA_SYSTEM_WEBHOOK_TARGETS",
        )
    for target in parsed:
        target["secret"] = secrets[target["name"]].strip()
    return parsed


def build_system_webhook_from_env(
    redis: Any,
    *,
    transport: Transport | None = None,
) -> SystemWebhookSink | SystemWebhookFanout | None:
    """Build the optional operator callback(s) from deployment config.

    With only the legacy pair this returns the same single ``SystemWebhookSink``
    as before. With named targets it returns a ``SystemWebhookFanout`` whose
    first member is the legacy target when that is configured.
    """
    url = (os.getenv("VEXA_SYSTEM_WEBHOOK_URL") or "").strip()
    secret = (os.getenv("VEXA_SYSTEM_WEBHOOK_SECRET") or "").strip()
    if bool(url) != bool(secret):
        raise RuntimeError(
            "VEXA_SYSTEM_WEBHOOK_URL and VEXA_SYSTEM_WEBHOOK_SECRET "
            "must be configured together",
        )
    extra = _extra_targets_from_env()
    if not url and not extra:
        return None
    timeout = _timeout(
        os.getenv("VEXA_SYSTEM_WEBHOOK_TIMEOUT_S", "10"),
        "VEXA_SYSTEM_WEBHOOK_TIMEOUT_S",
    )

    used_secrets = [secret] if secret else []
    for target in extra:
        if target["secret"] in used_secrets:
            raise RuntimeError(
                f"system webhook target {target['name']} must have its own "
                "secret, not one shared with another target",
            )
        used_secrets.append(target["secret"])

    sinks: list[SystemWebhookSink] = []
    if url:
        sinks.append(
            SystemWebhookSink(
                url=url,
                secret=secret,
                transport=transport or _httpx_transport(timeout),
                redis=redis,
                allow_private_http=_truthy(
                    os.getenv("VEXA_SYSTEM_WEBHOOK_ALLOW_PRIVATE_HTTP"),
                ),
            ),
        )
    for target in extra:
        sinks.append(
            SystemWebhookSink(
                name=target["name"],
                url=target["url"],
                secret=target["secret"],
                transport=transport
                or _httpx_transport(target["timeout_s"] or timeout),
                redis=redis,
                allow_private_http=target["allow_private_http"],
            ),
        )
    if not extra:
        return sinks[0]
    return SystemWebhookFanout(sinks)
