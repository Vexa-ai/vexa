"""What kind of action each meeting tool is, as MCP tool annotations.

A client reads them to decide which calls run without a confirmation: reading a transcript should not
ask, speaking in a call should. Only the meeting tools are described here. A tool of another domain is
listed without annotations, and the specification's defaults for those are the cautious ones: not
read-only, destructive, open world.
"""
from __future__ import annotations

from typing import Dict, Iterable

from mcp.types import Tool, ToolAnnotations


def _read(title: str) -> ToolAnnotations:
    return ToolAnnotations(title=title, readOnlyHint=True, destructiveHint=False,
                           idempotentHint=True, openWorldHint=False)


def _write(title: str, *, destructive: bool = False, idempotent: bool = False,
           open_world: bool = False) -> ToolAnnotations:
    return ToolAnnotations(title=title, readOnlyHint=False, destructiveHint=destructive,
                           idempotentHint=idempotent, openWorldHint=open_world)


#: ``open_world`` marks an effect outside this deployment: people in a call see or hear it, or a ticket
#: goes to a tracker. ``destructive`` marks what cannot be taken back.
ANNOTATIONS: Dict[str, ToolAnnotations] = {
    "parse_meeting_link": _read("Parse meeting link"),
    "get_bot_status": _read("Get bot status"),
    "list_meetings": _read("List meetings"),
    "get_meeting": _read("Get meeting"),
    "get_meeting_transcript": _read("Get meeting transcript"),
    "wait_for_signal": _read("Wait for a line in the call"),
    "search_transcripts": _read("Search transcripts"),
    "get_meeting_chat": _read("Read meeting chat"),
    "get_meeting_participants": _read("Get meeting participants"),
    "list_recordings": _read("List recordings"),
    "get_recording": _read("Get recording"),
    "bot_accounts_list": _read("List bot accounts"),
    "request_meeting_bot": _write("Send bot to meeting", open_world=True),
    "update_bot_config": _write("Change a bot's language", idempotent=True),
    "annotate_meeting": _write("Annotate meeting", idempotent=True),
    "record_voice_note": _write("Record a voice note"),
    "browser_session_open": _write("Sign a bot account in", open_world=True),
    "bot_account_verify": _write("Check a bot account", idempotent=True, open_world=True),
    "report_issue": _write("Report issue to Vexa", open_world=True),
    "stop_bot": _write("Remove bot from meeting", destructive=True, idempotent=True, open_world=True),
    "speak_in_meeting": _write("Speak in meeting", destructive=True, open_world=True),
    "delete_meeting": _write("Delete meeting", destructive=True, idempotent=True),
}


def annotate(tools: Iterable[Tool]) -> None:
    """Set ``annotations`` and ``title`` on the tools described above; leave the others as they are."""
    for tool in tools:
        found = ANNOTATIONS.get(tool.name)
        if found is not None:
            tool.annotations = found
            tool.title = found.title
