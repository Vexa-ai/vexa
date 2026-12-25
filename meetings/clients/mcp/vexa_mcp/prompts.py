"""MCP prompts — the 4 workflow prompts ported from 0.10.6 ``services/mcp/main.py``.

Edits from the source are ONLY where a referenced tool did not survive the port
(see the service README, "not yet ported"): meeting_prep no longer instructs
``update_meeting_data`` (no PATCH /meetings route in the 0.12 public API yet) and
post_meeting composes ``get_meeting_transcript`` + ``list_recordings`` instead of
the skipped ``get_meeting_bundle``/share-link tools.
"""
from __future__ import annotations

from typing import Dict, Optional

import mcp.types as mcp_types

from .tool_models import VALID_PLATFORMS

# A bot is started on every platform but these three, which are read here and never started.
_NEVER_STARTED = ("voice_note", "vexa_call", "upload")
# These two take a bot only where the deployment enables them (a shared login, a declared host).
_DEPLOYMENT_ENABLED = ("discord", "nextcloud_talk")
_BOT_PLATFORMS = (" | ".join(p for p in VALID_PLATFORMS if p not in _NEVER_STARTED)
                  + f" ({' and '.join(_DEPLOYMENT_ENABLED)} only where this deployment enables them)")
_ALL_PLATFORMS = " | ".join(VALID_PLATFORMS)

PROMPTS: Dict[str, mcp_types.Prompt] = {
    "vexa.meeting_prep": mcp_types.Prompt(
        name="vexa.meeting_prep",
        title="Vexa: Meeting Prep",
        description="Parse link and request the meeting bot.",
        arguments=[
            mcp_types.PromptArgument(
                name="meeting_url",
                description="Full meeting URL (recommended for Teams/Zoom).",
                required=False,
            ),
            mcp_types.PromptArgument(
                name="platform",
                description=f"{_BOT_PLATFORMS}; optional if meeting_url is provided.",
                required=False,
            ),
            mcp_types.PromptArgument(
                name="native_meeting_id",
                description="Native meeting ID (optional if meeting_url is provided).",
                required=False,
            ),
            mcp_types.PromptArgument(
                name="notes",
                description="Optional notes/agenda/context for the meeting.",
                required=False,
            ),
        ],
    ),
    "vexa.during_meeting": mcp_types.Prompt(
        name="vexa.during_meeting",
        title="Vexa: During Meeting",
        description="Check bot status and retrieve current transcript snapshot.",
        arguments=[
            mcp_types.PromptArgument(name="platform", description=_BOT_PLATFORMS, required=True),
            mcp_types.PromptArgument(name="native_meeting_id", description="The platform's own meeting id — exactly the `native_meeting_id` the tools return", required=True),
        ],
    ),
    "vexa.post_meeting": mcp_types.Prompt(
        name="vexa.post_meeting",
        title="Vexa: Post Meeting",
        description="Fetch transcript + recordings and produce follow-ups.",
        arguments=[
            mcp_types.PromptArgument(name="platform", description=_ALL_PLATFORMS, required=True),
            mcp_types.PromptArgument(name="native_meeting_id", description="The platform's own meeting id — exactly the `native_meeting_id` the tools return", required=True),
        ],
    ),
    "vexa.teams_link_help": mcp_types.Prompt(
        name="vexa.teams_link_help",
        title="Vexa: Teams Link Help",
        description="Supported Teams links and their passcodes.",
        arguments=[
            mcp_types.PromptArgument(name="meeting_url", description="Teams meeting URL from the user", required=False),
        ],
    ),
}


def get_prompt_result(name: str, arguments: Optional[Dict[str, str]] = None) -> mcp_types.GetPromptResult:
    args = arguments or {}

    def t(text: str) -> mcp_types.TextContent:
        return mcp_types.TextContent(type="text", text=text)

    if name == "vexa.meeting_prep":
        meeting_url = (args.get("meeting_url") or "").strip()
        platform = (args.get("platform") or "").strip()
        native_meeting_id = (args.get("native_meeting_id") or "").strip()
        notes = (args.get("notes") or "").strip()

        return mcp_types.GetPromptResult(
            description="Meeting prep flow using Vexa MCP tools.",
            messages=[
                mcp_types.PromptMessage(
                    role="user",
                    content=t(
                        "You are helping me prepare a meeting using Vexa.\n\n"
                        "Goals:\n"
                        "1. Identify meeting platform + native meeting id (+ passcode if needed).\n"
                        "2. Request the meeting bot (idempotent).\n\n"
                        "Rules:\n"
                        "- Prefer calling `parse_meeting_link` when `meeting_url` is provided.\n"
                        "- When requesting a bot, pass `meeting_url` if you have it; otherwise use "
                        "`native_meeting_id` (+ `passcode` for Teams, from ?p=).\n"
                        "- Keep any provided notes in the conversation for the post-meeting summary "
                        "(storing notes on the meeting record is not available via this MCP yet).\n\n"
                        f"Input:\n- meeting_url: {meeting_url or '(none)'}\n"
                        f"- platform: {platform or '(none)'}\n"
                        f"- native_meeting_id: {native_meeting_id or '(none)'}\n"
                        f"- notes: {notes or '(none)'}\n\n"
                        "Now do the tool calls and tell me what you did and what to do next."
                    ),
                )
            ],
        )

    if name == "vexa.during_meeting":
        platform = (args.get("platform") or "").strip()
        native_meeting_id = (args.get("native_meeting_id") or "").strip()
        return mcp_types.GetPromptResult(
            description="During-meeting helper prompt using Vexa MCP tools.",
            messages=[
                mcp_types.PromptMessage(
                    role="user",
                    content=t(
                        "You are my during-meeting assistant using Vexa.\n\n"
                        f"Meeting: platform={platform}, id={native_meeting_id}\n\n"
                        "Steps:\n"
                        "- Call `get_bot_status` to confirm the bot is active / requested.\n"
                        "- Call `get_meeting_transcript` to fetch the current transcript snapshot.\n"
                        "- If the transcript is empty, explain whether the meeting may not have started, "
                        "bot may not be admitted yet, or transcription isn't producing segments.\n\n"
                        "Then summarize key points and action items so far."
                    ),
                )
            ],
        )

    if name == "vexa.post_meeting":
        platform = (args.get("platform") or "").strip()
        native_meeting_id = (args.get("native_meeting_id") or "").strip()
        return mcp_types.GetPromptResult(
            description="Post-meeting helper prompt using Vexa MCP tools.",
            messages=[
                mcp_types.PromptMessage(
                    role="user",
                    content=t(
                        "You are my post-meeting assistant using Vexa.\n\n"
                        f"Meeting: platform={platform}, id={native_meeting_id}\n\n"
                        "Steps:\n"
                        "- Call `get_meeting_transcript` to fetch the meeting status, notes, and segments.\n"
                        "- Call `list_recordings` (optionally `get_recording`) if recordings are expected.\n"
                        "- Produce:\n"
                        "  1) concise summary\n"
                        "  2) decisions\n"
                        "  3) action items with owners (if known) and due dates (if mentioned)\n"
                        "  4) open questions\n"
                    ),
                )
            ],
        )

    if name == "vexa.teams_link_help":
        meeting_url = (args.get("meeting_url") or "").strip()
        return mcp_types.GetPromptResult(
            description="Teams link troubleshooting prompt.",
            messages=[
                mcp_types.PromptMessage(
                    role="user",
                    content=t(
                        "Help me troubleshoot a Microsoft Teams meeting link for Vexa.\n\n"
                        f"User link: {meeting_url or '(none provided)'}\n\n"
                        "Checklist:\n"
                        "- If link is `teams.live.com/meet/<id>?p=<passcode>`:\n"
                        "  - native_meeting_id = <id> (10-17 digits)\n"
                        "  - passcode = value of ?p= (often required)\n"
                        "  - Prefer using `meeting_url` directly with `request_meeting_bot`.\n"
                        "- Enterprise `teams.microsoft.com/meet/<id>?p=<passcode>` short links are supported; "
                        "legacy `/l/meetup-join/...` links are forwarded as raw URLs.\n"
                        "- If the passcode is refused, show the reason Vexa gave and ask for a corrected link.\n\n"
                        "If a link is provided, call `parse_meeting_link` and show the extracted fields."
                    ),
                )
            ],
        )

    raise ValueError(f"Unknown prompt: {name}")
