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
    """A field of the request cannot be used. The message is what a 422 carries."""


class NoSuchCall(Exception):
    """The call has ended, never was, or was not opened to this caller. It does not say which."""


class CallFull(Exception):
    """As many people are in the call as it takes. Answered `409 call_full`."""


class OwnServerUnavailable(RuntimeError):
    """A person's own LiveKit server cannot be kept or used: no credential broker, or it did not answer."""


class CallServerFailed(RuntimeError):
    """The LiveKit server refused or did not answer. The message names the method and the status."""
