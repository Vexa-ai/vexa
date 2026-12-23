"""A failed runtime call as it is told and logged, and stored failure texts as they are shown.

A person gets one fixed sentence per KIND of failure and a reference (the workload id). The log gets the
kind, the status and the length of the runtime's answer (``for_log``); the runtime's own log has the
details under the same workload id. Free text on a row is shown masked (``safe_row_data``).
"""
from __future__ import annotations

import re
from typing import Any

from vexa_meeting_api.doors.outbound import speech_fault
from vexa_meeting_api.doors.outbound.text_mask import MASK, PAIR_NAMES, PAIR_VALUE, is_count, is_credential_name, mask, names_a_credential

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


# ── stored texts, as they are shown ──────────────────────────────────────────────────────────────

#: The longest text that is shown, and how much more is read so that what crosses the end is still seen whole.
MAX_TEXT, _AHEAD = 2048, 1024
#: Technical texts that are shown as the plain sentence.
_TECHNICAL = ("runtime kernel returned ", "workload dead on spawn:")
#: A Meet respawn's reason (lifecycle/meet_respawn.py): what happened to the last pod, then why the next
#: one did not start.
_NEXT_POD = "; the next bot could not start: "
RESPAWN_HEADS = ("Google Meet refused the join", "the bot could not join before the lobby")
#: The second halves that are shown as they are.
_OURS = re.compile(
    rf"(?:{'|'.join(re.escape(s) for s in (PLAIN, *SENTENCES.values()))})(?: Reference: [A-Za-z0-9-]{{1,80}})?"
    r"|an internal error|runtime kernel: owner quota exceeded"
    r"|User has reached the maximum concurrent bot limit \(\d{1,9}\)\.")
#: The ``meeting.data`` keys that hold free text, on their own or anywhere inside, in the order the budget is
#: spent: why a bot failed first, its log last.
TEXT_KEYS = ("failure_reason", "auto_join_error", "reason", "last_error", "error_details", "join_evidence",
             "stt_fault", "meet_respawn", "completion_history", "status_transition", "bot_logs")
SPEECH_FAULT = "stt_fault"
MAX_DEPTH = 32
#: How much of one row is read: the characters of its texts and keys, and ``_PER_ITEM`` for each value, so
#: that very many short ones count too. What comes after is shown as the mask. A full bot log is 50 KB.
ROW_BUDGET, _PER_ITEM = 256 * 1024, 16
#: The same for all rows of one list together, and what each of its rows has for itself before it takes from
#: that: an ordinary reason is shown however much the rows before it hold.
LIST_BUDGET, ROW_SHARE = 256 * 1024, 1024


def safe_text(value: Any) -> Any:
    """A stored text fit to show: cut to ``MAX_TEXT``, credentials masked, and a technical one as the plain
    sentence. Any other text is the same object, and so is what is not a text."""
    if not isinstance(value, str):
        return value
    stored, cut = value, len(value) > MAX_TEXT + _AHEAD
    value = value[:MAX_TEXT + _AHEAD]
    head, phrase, rest = value.partition(_NEXT_POD)
    if phrase:
        if head not in RESPAWN_HEADS:
            return PLAIN
        return value if _OURS.fullmatch(rest) else head + phrase + PLAIN
    if any(mark in value for mark in _TECHNICAL):
        return PLAIN
    shown = mask(speech_fault.without_details(value))
    # the last part of a cut text may hold half a credential: it is not shown
    shown = shown[:min(MAX_TEXT, len(shown) - _AHEAD) if cut else MAX_TEXT]
    return stored if shown == stored else shown


def _masked(value: Any) -> Any:
    """What is shown in place of a credential, whatever its type. A yes or no, and an empty value, hold none."""
    empty = value is None or isinstance(value, bool) or value in ("", [], {}, MASK)
    return value if empty else MASK


class Budget:
    """What one answer may read. One object for all rows of a list."""

    def __init__(self, left: int = ROW_BUDGET, share: int = 0) -> None:
        self.left, self.share = left, share

    @classmethod
    def of_a_list(cls) -> "Budget":
        return cls(LIST_BUDGET, ROW_SHARE)


class _Row:
    """One reading of a row. ``safe`` gives the same object when nothing in it changes."""

    def __init__(self, budget: Budget) -> None:
        self.budget, self.own = budget, budget.share

    def _spend(self, characters: int) -> bool:
        cost = _PER_ITEM + characters
        if cost <= self.own:
            self.own -= cost
            return True
        self.budget.left -= cost
        return self.budget.left >= 0

    def speech_fault(self, value: Any) -> Any:
        return speech_fault.report(value) if self._spend(_PER_ITEM * speech_fault.size(value)) else _masked(value)

    def safe(self, value: Any, depth: int = 0) -> Any:
        """``safe_text`` on every text inside, at any depth, and the mask for what a credential's name holds."""
        if isinstance(value, str):
            return safe_text(value) if self._spend(min(len(value), MAX_TEXT + _AHEAD)) else _masked(value)
        if not isinstance(value, (dict, list)) or not value:
            return value
        if depth >= MAX_DEPTH or not self._spend(0):
            return MASK
        return self._dict(value, depth) if isinstance(value, dict) else self._list(value, depth)

    def _dict(self, value: dict, depth: int) -> Any:
        paired = any(names_a_credential(value.get(n)) for name in PAIR_NAMES for n in (name, name.capitalize()))
        out: Any = {}
        same = True
        for k, v in value.items():
            if not self._spend(len(k) if isinstance(k, str) else 0):
                return {**out, MASK: MASK}                 # the rest is not read
            secret = is_credential_name(k) or (paired and isinstance(k, str) and k.lower() == PAIR_VALUE)
            shown = _masked(v) if secret and not is_count(k, v) else self.safe(v, depth + 1)
            same = same and shown is v
            name = safe_text(k)                            # a name can hold a credential too
            if name is not k:
                same, name = False, name if name not in value and name not in out else f"{name} {len(out)}"
            out[name] = shown
        return value if same else out

    def _list(self, value: list, depth: int) -> Any:
        if len(value) == 2 and names_a_credential(value[0]) and isinstance(value[1], str):
            return value if _masked(value[1]) is value[1] else [value[0], MASK]      # a header as a pair
        out = []
        for v in value:
            if not self._spend(0):
                return [*out, MASK]
            out.append(self.safe(v, depth + 1))
        return value if all(a is b for a, b in zip(out, value)) else out


def safe_row_data(data: dict, budget: "Budget | None" = None) -> dict:
    """``meeting.data`` with every text under ``TEXT_KEYS`` fit to show, within ``ROW_BUDGET``, or within the
    ``budget`` the rows of one list share. Same object when nothing changes; never mutates the stored one."""
    changed, row = {}, _Row(budget or Budget())
    for key in TEXT_KEYS:
        if key in data:
            shown = row.safe(data[key]) if key != SPEECH_FAULT else row.speech_fault(data[key])
            if shown is not data[key]:
                changed[key] = shown
    return {**data, **changed} if changed else data
