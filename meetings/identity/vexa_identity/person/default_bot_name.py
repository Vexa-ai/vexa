"""The name a person's bot goes by while they chose none. Everybody in the call reads it, and the person who may let
the bot in reads it at the door."""
import os

DEFAULT_BOT_NAME_ENV = "VEXA_DEFAULT_BOT_NAME"
BUILT_IN = "Vexa"
#: The longest name a person may choose themselves.
LONGEST = 100


def default_bot_name() -> str:
    return os.getenv(DEFAULT_BOT_NAME_ENV, "").strip()[:LONGEST] or BUILT_IN
