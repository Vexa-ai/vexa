"""The launch document (bot-hot.v1 ``Launch``): what a bot is told to run. It goes to the bot in the
environment variable VEXA_BOT_HOT_CONFIG, never inside its invocation."""
from __future__ import annotations

import json
from typing import Callable

from vexa_meeting_api.bots.hot.choice import Choice
from vexa_meeting_api.bots.hot.run_shape import KINDS

ENV_VAR = "VEXA_BOT_HOT_CONFIG"
SCHEMA_NAME = "bot-hot.v1"
LONG_LINK = 4000             # the longest URL the contract takes
MAX_CONFIG_BYTES = 64_000    # Linux starts no process with an environment string over 128 KiB


def launch_document(choice: Choice, link: Callable[[str], str]) -> dict:
    """The run of ``choice`` as a Launch: its values, and for each bundle its version, hash, signature and
    a download URL made by ``link``."""
    r = choice.run
    doc: dict = {"schema": SCHEMA_NAME}
    if r.join_policy:
        doc["joinPolicy"] = r.join_policy
    if r.settings:
        doc["settings"] = r.settings
    if r.settings_by_language:
        doc["settingsByLanguage"] = r.settings_by_language
    for kind in KINDS:
        if r.code[kind]:
            version, a = r.code[kind]
            doc[kind] = {"version": version, "sha256": a["sha256"], "url": link(a["key"]),
                         "signature": a["signature"], "keyId": a["key_id"], "api": a["api"]}
    return doc


def encode(choice: Choice, link: Callable[[str], str]) -> str:
    """The launch document as the compact JSON that goes in ``ENV_VAR``."""
    return json.dumps(launch_document(choice, link), ensure_ascii=False, separators=(",", ":"))


def without_setting(config: str, group: str, name: str) -> str:
    """An encoded launch document without one of its settings: the bot then keeps what its environment says."""
    doc = json.loads(config)
    given = doc.get("settings", {}).get(group, {})
    given.pop(name, None)
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"))


def fits(config: str) -> bool:
    """Whether an encoded launch document is small enough to start a process with."""
    return len(config.encode()) <= MAX_CONFIG_BYTES
