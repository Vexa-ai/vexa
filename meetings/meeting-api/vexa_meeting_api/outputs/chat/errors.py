"""The ways a chat send or a status read fails. The router gives each one its HTTP answer.
"""
from __future__ import annotations


class UnsupportedPlatform(Exception):
    """No bot of ours joins this platform."""

    def __init__(self, platform: str, supported: frozenset[str]) -> None:
        super().__init__(f"unsupported platform '{platform}' — "
                         f"must be one of: {', '.join(sorted(supported))}")


class ChatNotSupported(Exception):
    """The platform's bot cannot type into the meeting's chat."""

    def __init__(self, platform: str, supported: frozenset[str]) -> None:
        super().__init__(f"in-meeting chat cannot be sent on '{platform}' — "
                         f"supported: {', '.join(sorted(supported))}")


class ChatTextRefused(Exception):
    """The body carries no usable `text`: not JSON, blank, or too long."""


class NoActiveMeeting(Exception):
    """The caller has no running meeting row for the room."""

    def __init__(self) -> None:
        super().__init__("No active meeting for this bot")


class BotNotInMeeting(Exception):
    """The caller has a row, but its bot is still booting, in the lobby, or asked to stop."""

    def __init__(self, status: str) -> None:
        super().__init__(f"the bot is not in the meeting (status '{status}') — "
                         "chat can be sent once it has been admitted")


class NoBotListening(Exception):
    """The act was published and no bot received it. Nothing was sent."""

    def __init__(self) -> None:
        super().__init__("no bot was listening in the meeting; the message was not sent — "
                         "retry once the bot is in the meeting")


class ChatRateExceeded(Exception):
    """The meeting already took its posts for this window. Nothing was sent."""

    def __init__(self, limit: int, window: int, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__(f"this meeting takes at most {limit} chat messages every {window} "
                         f"seconds; the message was not sent — retry after {retry_after} s")


class ChatBusUnavailable(Exception):
    """The command bus (Redis) is unreachable. Nothing was sent."""

    def __init__(self) -> None:
        super().__init__("bot command bus (redis) unavailable; the message was not sent — retry")


class ChatStatusUnavailable(Exception):
    """The delivery records, kept on the command bus, cannot be read."""

    def __init__(self) -> None:
        super().__init__("bot command bus (redis) unavailable — retry")


class NoSuchChatSend(Exception):
    """No send with this id that the caller may read."""

    def __init__(self) -> None:
        super().__init__("No such chat message")
