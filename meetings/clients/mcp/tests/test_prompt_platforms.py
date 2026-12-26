"""The prompts tell an agent only what the service does: every platform it serves, and no passcode
rule that no code holds."""
from __future__ import annotations

from vexa_mcp.prompts import PROMPTS, get_prompt_result
from vexa_mcp.tool_models import VALID_PLATFORMS

NEVER_STARTED = {"voice_note", "vexa_call", "upload"}


def _platforms(prompt: str) -> set:
    arg = next(a for a in PROMPTS[prompt].arguments if a.name == "platform")
    return {p.strip() for p in arg.description.split("(")[0].split("|")}


def test_a_prompt_that_starts_or_watches_a_bot_names_every_platform_a_bot_joins():
    for prompt in ("vexa.meeting_prep", "vexa.during_meeting"):
        assert _platforms(prompt) == set(VALID_PLATFORMS) - NEVER_STARTED, prompt


def test_a_platform_a_deployment_must_enable_is_said_to_be_so():
    for prompt in ("vexa.meeting_prep", "vexa.during_meeting"):
        arg = next(a for a in PROMPTS[prompt].arguments if a.name == "platform")
        assert "discord and nextcloud_talk only where this deployment enables them" in arg.description, prompt


def test_the_post_meeting_prompt_names_every_platform_a_meeting_is_read_on():
    assert _platforms("vexa.post_meeting") == set(VALID_PLATFORMS)


def test_the_teams_prompt_states_no_passcode_length_or_alphabet():
    text = get_prompt_result("vexa.teams_link_help", {}).messages[0].content.text
    assert "8-20" not in text and "alphanumeric" not in text, text
    assert "requirement" not in PROMPTS["vexa.teams_link_help"].description
