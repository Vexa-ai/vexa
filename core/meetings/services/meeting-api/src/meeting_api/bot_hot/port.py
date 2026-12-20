"""Where a deployment's hot files come from: the one port between the open engine and a deployment's own storage.

The engine verifies everything it is given (the signature, the revision floor, the schema, the bounds) and keeps
the last good document. A source only fetches bytes and makes the links bots download bundles from. Without a
source configured, ``BuiltIn`` has no files and every bot runs its image.

One switch: ``VEXA_BOT_HOT_SOURCE`` names the source as ``module:factory``. Unset: ``BuiltIn``. Set but not
importable, or a factory that raises, stops the service at start: a typo never silently turns hot bots off.
A source that fails to read at run time is not a start failure: the engine keeps its last good document.
"""

import importlib
import os
from typing import Optional, Protocol

ENV_SOURCE = "VEXA_BOT_HOT_SOURCE"


class HotSource(Protocol):
    def read(self, key: str) -> Optional[bytes]:
        """The object's bytes, or None when there is no such object. May raise on a failed read."""
        ...

    def link(self, key: str) -> str:
        """A URL a bot downloads this object from."""
        ...


class BuiltIn:
    """No hot files: every launch runs the image's own code and values."""

    def read(self, key: str) -> Optional[bytes]:
        return None

    def link(self, key: str) -> str:
        raise LookupError("no hot source: there are no bundles")


def load_source() -> HotSource:
    """Called once when the app is created, before it answers health checks."""
    spec = (os.getenv(ENV_SOURCE) or "").strip()
    if not spec:
        return BuiltIn()
    module, sep, name = spec.partition(":")
    if not (module and sep and name):
        raise RuntimeError(f"{ENV_SOURCE} must be module:factory")
    source = getattr(importlib.import_module(module), name)()
    if not (callable(getattr(source, "read", None)) and callable(getattr(source, "link", None))):
        raise TypeError(f"{ENV_SOURCE}: {spec} made a {type(source).__name__}, which has no read(key) and link(key)")
    return source
