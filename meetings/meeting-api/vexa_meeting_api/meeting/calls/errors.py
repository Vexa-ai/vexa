"""Why a call could not start."""
from __future__ import annotations


class CallsNotDeployed(Exception):
    """This deployment runs no LiveKit server (no `LIVEKIT_URL`). Answered `503 calls_not_deployed`."""


class CallsMisconfigured(Exception):
    """A `CALL_*` setting is no usable number. The message is fixed and safe for the caller;
    `setting` and `minimum` are for the operator's log."""

    def __init__(self, setting: str, minimum: int):
        super().__init__("Calls are not set up correctly on this server. Whoever runs this server has to fix it.")
        self.setting, self.minimum = setting, minimum


class CallRequestRefused(ValueError):
    """The request names a bad `session_id` or `transcribe`. The message is what a 422 carries."""
