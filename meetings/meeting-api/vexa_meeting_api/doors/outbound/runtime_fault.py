"""A failed runtime call as it is told and logged: one fixed sentence per kind of failure, and a reference.

A person gets the sentence and the workload id. The log gets the kind, the status and the length of
the runtime's answer; the runtime's own log has the details under the same workload id.
"""
from __future__ import annotations

import re


IMAGE_MISSING = "image_missing"
NO_CAPACITY = "no_capacity"
REFUSED = "refused"
NOT_STARTED = "not_started"
CREDENTIAL = "credential"
NOT_RECORDED = "not_recorded"
NOT_WRITTEN = "not_written"
RUNTIME_ERROR = "runtime_error"

#: The whole vocabulary a person can be shown.
SENTENCES = {
    IMAGE_MISSING: "The bot could not be started: its image is not available to the runtime.",
    NO_CAPACITY: "The bot could not be started: the deployment has no room for another bot right now.",
    REFUSED: "The bot could not be started: the runtime refused the request.",
    NOT_STARTED: "The bot could not be started. Try again; if it repeats, send support the reference.",
    CREDENTIAL: "The bot could not be started: its Redis credential could not be issued.",
    NOT_RECORDED: "The bot was started but could not be recorded, so it was stopped.",
    NOT_WRITTEN: "The bot could not be recorded, so it was not started.",
    RUNTIME_ERROR: "The bot runtime answered with an error.",
}

#: ``NOT_STARTED`` where there is no reference to send.
PLAIN = "The bot could not be started."

#: How the runtime's own backends begin two causes worth naming, matched from the body's FIRST byte:
#: only fixed words and names built from our ids come before the cause, so nothing a caller put in the
#: spec can choose it. Docker: ``docker create <name> failed (404): …``; Kubernetes: the pod's create,
#: through the API or through kubectl.
PREFIX_BYTES = 2048
_IMAGE_MISSING = re.compile(
    rb'\{"detail": ?"(?:docker create [A-Za-z0-9_.-]{1,200} failed \(404\): (?:\{\\"message\\": ?\\")?)?'
    rb'No such image: ')
_NO_CAPACITY = re.compile(
    rb'\{"detail": ?"(?:k8s API POST /api/v1/namespaces/[a-z0-9-]{1,63}/pods: 403 [A-Za-z]{0,40}: '
    rb'|kubectl create -f - (?:-o json )?(?:(?:-n|--namespace) [a-z0-9-]{1,63} )?failed: Error from server \(Forbidden\): '
    rb'(?:error when creating \\"STDIN\\": )?)'
    rb'pods \\"[a-z0-9.-]{1,253}\\" is forbidden: exceeded quota: ')


def kind_of(status: int, body: bytes = b"") -> str:
    """The kind of a create the runtime answered with ``status`` and the raw ``body``."""
    if 400 <= status < 500:
        return REFUSED
    if status == 502:
        start = body[:PREFIX_BYTES]
        if _IMAGE_MISSING.match(start):
            return IMAGE_MISSING
        if _NO_CAPACITY.match(start):
            return NO_CAPACITY
    return NOT_STARTED


def sentence(kind: str, reference: str = "") -> str:
    said = SENTENCES.get(kind, SENTENCES[NOT_STARTED])
    if kind == NOT_STARTED and not reference:
        return PLAIN
    return f"{said} Reference: {reference}" if reference else said


def for_log(exc: BaseException) -> dict:
    """An exception from a runtime call as log fields: its type, kind, status and length. The
    caller adds the workload id; the trace id is in every line."""
    fields = {"error": type(exc).__name__}
    for name in ("kind", "status", "text_length"):
        value = getattr(exc, name, None)
        if value is not None:
            fields[name] = value
    return fields


def __getattr__(name: str):
    """The names of `stored_text` for a folder that still imports them from here."""
    if name in ("Budget", "RESPAWN_HEADS", "safe_row_data", "safe_text"):
        from vexa_meeting_api.doors.outbound import stored_text

        return getattr(stored_text, name)
    raise AttributeError(name)
