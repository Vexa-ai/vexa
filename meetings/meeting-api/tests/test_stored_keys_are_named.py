"""Every key the service writes on a meeting's ``data`` is named: shown, or left out of every answer and webhook.

The projections drop named keys and send the rest (meeting/record/projection.py), so a new key goes out unless
somebody says otherwise. This test reads the source for the keys that are written and fails on one nobody named.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import vexa_meeting_api
from vexa_meeting_api.bots.lifecycle.status_webhook import build_requested_envelope, build_system_status_envelope
from vexa_meeting_api.events.webhooks.envelope import INTERNAL_DATA_KEYS, clean_meeting_data
from vexa_meeting_api.meeting.record.projection import (
    OPT_IN_KEYS, OWNER_ONLY_KEYS, RESPONSE_OMIT_KEYS, SENSITIVE_OMIT_KEYS, project_list_data, project_response_data,
)
from vexa_meeting_api.meeting.record.room_plan import KEYS as ROOM_PLAN_KEYS
from vexa_meeting_api.outputs.transcripts.ports import GONE_FIELDS, KEPT_FIELDS

PACKAGE = Path(vexa_meeting_api.__file__).parent

#: Sent to whoever may read the meeting. A key belongs here only when a reader has a use for it.
SHOWN = frozenset({
    # what the person planned and wrote
    "title", "notes", "metadata", "docs", "attendees", "participants", "scheduled_at", "upload", "share_settings",
    "workspace_id", "workspace_source", "workspace_unbound",
    # the calendar it came from, and whether a bot joins by itself
    "calendar_sources", "calendar_uid", "calendar_connection_id", "calendar_name", "calendar_managed",
    "calendar_scheduled_at",
    "auto_join", "auto_join_user_set", "auto_join_waiting", "auto_join_error", "auto_join_last_attempt",
    "auto_join_next_retry",
    # what the run was asked for, and under what terms and account
    "constructed_meeting_url", "transcribe_enabled", "recording_enabled", "transcription_language",
    "voice_agent_enabled", "chat_unavailable", "chat_notice_first", "chat_leave_out_words", "max_bot_time", "leave_times_held", "source", "call", "voice_note", "room_principal", "admission_queue", "service_authority",
    "bot_account_id", "bot_account_verified_at",
    # how it went
    "status_transition", "stop_requested", "completion_reason", "completion_history", "failure_reason",
    "failure_stage", "reason", "last_error", "join_evidence", "stt_fault", "recording_fault", "bot_resources",
    # what it left
    "recordings", "segments_captured", "service_provenance", "transcript_finalize_failed", "transcript_import",
    "artifact_deletion", "delete_when_ended",
    # the voices of a voice note: their state and the names a person gave
    "voices",
})

#: Found by the reading below, but written on something else than a meeting's ``data``.
NOT_ON_A_MEETING = frozenset({
    "meeting", "status_change", "waiting",                              # an event's payload
    "sessions",                                                         # the answer to a start
    "room", "url", "session_id", "transcribed", "transcription_switchable", "max_duration_sec",  # a call's own part
    "listener_state", "listener_ts", "listener_mode", "listener_noted_index", "listener_noted_ts",  # `metadata`
    "segments", "segment_ids",                                          # a transcript message
    "last_sync", "counts", "calendar_id",                               # a calendar's sync state
    "link",                                                             # a part of `auto_join_waiting`
})

#: What a function calls the ``data`` it writes to. The two short names are such a dict in one file only.
_NAMES = {"data", "patch", "merged", "waiting", "spawned", "fresh", "stamp", "claimed", "new_data"}
_NAMES_IN = {"record.py": {"d"}, "provenance.py": {"out"}}
_ARGUMENTS = {"data", "data_patch", "patch"}
_MERGES = {"merge_meeting_data", "merge_data"}


def _sources() -> dict[Path, ast.Module]:
    return {f: ast.parse(f.read_text()) for f in sorted(PACKAGE.rglob("*.py"))
            if not {"tests", "fakes"} & set(f.parts) and f.name != "fakes.py"}


def _constants(tree: ast.Module) -> dict[str, str]:
    """The module's own ``NAME = "text"`` lines, a tuple of them included."""
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            pairs = zip(target.elts, node.value.elts) if (
                isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)) else [(target, node.value)]
            out.update({t.id: v.value for t, v in pairs if isinstance(t, ast.Name)
                        and isinstance(v, ast.Constant) and isinstance(v.value, str)})
    return out


class _Written:
    """The keys written on a meeting's ``data``, each with one place that writes it."""

    def __init__(self, trees: dict[Path, ast.Module]) -> None:
        self.found: dict[str, str] = {}
        self._constants = {f: _constants(t) for f, t in trees.items()}
        self._functions: dict[str, list] = {}
        self._followed: set = set()
        for f, tree in trees.items():
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self._functions.setdefault(node.name, []).append((f, node))
        for f, tree in trees.items():
            self._read(f, tree)

    def _key(self, f: Path, node) -> None:
        if isinstance(node, ast.Constant):
            names = {node.value} if isinstance(node.value, str) else set()
        else:
            name = getattr(node, "id", getattr(node, "attr", None))
            here = self._constants[f].get(name)
            names = {here} if here else {c[name] for c in self._constants.values() if name in c}
        for name in names:
            self.found.setdefault(name, f"{f.relative_to(PACKAGE)}:{node.lineno}")

    def _dict(self, f: Path, node) -> None:
        """The keys of a dict, of what is spread into it, and of what a function called for it returns."""
        if isinstance(node, ast.Await):
            node = node.value
        if isinstance(node, ast.IfExp):
            self._dict(f, node.body)
            self._dict(f, node.orelse)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                self._dict(f, value) if key is None else self._key(f, key)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name in self._followed or len(self._functions.get(name, ())) != 1:
                return
            self._followed.add(name)
            (where, function), = self._functions[name]
            for inner in ast.walk(function):
                if isinstance(inner, ast.Return) and inner.value is not None:
                    self._dict(where, inner.value)

    def _is_data(self, f: Path, node) -> bool:
        if isinstance(node, ast.Subscript):
            return isinstance(node.slice, ast.Constant) and node.slice.value == "data"
        name = getattr(node, "id", None)
        return name in _NAMES or name in _NAMES_IN.get(f.name, ())

    def _read(self, f: Path, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Subscript) and self._is_data(f, target.value):
                        self._key(f, target.slice)
                    elif self._is_data(f, target) and node.value is not None:
                        self._dict(f, node.value)
            elif isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", None))
                for argument in node.keywords:
                    if argument.arg in _ARGUMENTS:
                        self._dict(f, argument.value)
                on_data = isinstance(node.func, ast.Attribute) and self._is_data(f, node.func.value)
                if name in _MERGES or (name == "update" and on_data):
                    for argument in node.args:
                        self._dict(f, argument)
                elif name == "setdefault" and on_data and node.args:
                    self._key(f, node.args[0])


@pytest.fixture(scope="module")
def written() -> dict[str, str]:
    return _Written(_sources()).found


def test_the_reading_finds_the_keys_known_to_be_written(written):
    """One key per way of writing: by name, by a constant, in a merge, and through a function that returns it."""
    assert {"service_authority", "meet_respawn", "workload_left", "queued_request", "share_grants",
            "stop_requested_at", "webhook_secret", "booking", "retained_context"} <= set(written)


def test_every_written_key_is_named_as_shown_or_left_out(written):
    named = SHOWN | NOT_ON_A_MEETING | RESPONSE_OMIT_KEYS | OPT_IN_KEYS | INTERNAL_DATA_KEYS
    new = {k: where for k, where in written.items() if k not in named}
    assert not new, (
        "these keys are written on a meeting's data and would go out in answers and webhooks. Bookkeeping of the "
        f"service belongs in SENSITIVE_OMIT_KEYS (meeting/record/projection.py); a key for readers, in SHOWN here: {new}")


def test_every_written_key_is_named_as_kept_or_gone_when_the_meeting_is_deleted(written):
    """The reading sees a key that is written by its name; a planned room's keys are written in a loop over their list."""
    written = {**written, **dict.fromkeys(ROOM_PLAN_KEYS, "meeting/record/room_plan.py")}
    new = {k: where for k, where in written.items() if k not in KEPT_FIELDS | GONE_FIELDS | (NOT_ON_A_MEETING - {"room"})}
    assert not new, (
        "these keys are written on a meeting's data and a deletion takes them out with nobody having said so. List each in "
        f"outputs/transcripts/ports.py: KEPT_FIELDS when it must outlive the meeting, else GONE_FIELDS: {new}")


def test_the_lists_name_only_what_is_written_and_no_key_twice(written):
    assert not (SHOWN | NOT_ON_A_MEETING) - set(written)
    assert not SHOWN & NOT_ON_A_MEETING
    assert not SHOWN & (RESPONSE_OMIT_KEYS | OPT_IN_KEYS)


@pytest.mark.parametrize("key", sorted(SENSITIVE_OMIT_KEYS | OPT_IN_KEYS))
def test_a_key_left_out_reaches_nobody(key):
    data = {"title": "t", key: {"state": "running"}}
    for owner in (True, False):
        assert project_response_data(data, viewer_is_owner=owner) == {"title": "t"}
        assert project_list_data(data, viewer_is_owner=owner) == {"title": "t"}
    assert clean_meeting_data(data) == {"title": "t"}


@pytest.mark.parametrize("key", sorted(SENSITIVE_OMIT_KEYS | OPT_IN_KEYS))
def test_a_key_left_out_is_not_in_the_operators_events(key):
    """The events for a status written outside the state machine take the row as it is stored."""
    meeting = {"id": 1, "platform": "google_meet", "data": {"title": "t", key: {"state": "running"}}}
    for envelope in (build_requested_envelope(meeting, connection_id="c"),
                     build_system_status_envelope(meeting, connection_id="c", new_status="failed", old_status="joining",
                                                  transition_source="fail_meeting")):
        assert envelope["data"]["meeting"]["data"] == {"title": "t"}
    assert key in meeting["data"]


@pytest.mark.parametrize("key", sorted(OWNER_ONLY_KEYS))
def test_an_owners_key_reaches_no_other_reader(key):
    data = {"title": "t", key: "x"}
    assert project_response_data(data) == project_list_data(data) == {"title": "t"}
