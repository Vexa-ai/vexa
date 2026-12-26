"""The ways the operator's webhook configuration can be wrong. Each refuses the boot; none echoes a secret."""
from __future__ import annotations


class SystemTargetInvalid(ValueError):
    """One target's name, URL or secret is not acceptable."""


class SystemTargetsMisconfigured(RuntimeError):
    """The environment keys disagree with each other: a URL without its secret, a target without one, a shared secret."""
