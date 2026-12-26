"""How a deployment's hot source fails. A launch never fails by hot bots: the last good rollout serves,
else the image."""


class HotSourceMisconfigured(RuntimeError):
    """VEXA_BOT_HOT_SOURCE is set and no source can be made from it. The service does not start."""


class NoHotSource(LookupError):
    """A bundle link was asked of a deployment that has no hot source."""
