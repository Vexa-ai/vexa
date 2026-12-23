"""A workload id made safe to be part of a container, Pod or file name."""
from __future__ import annotations

import hashlib
import re


#: What a container name (Docker's own rule) and a single file-name component may be.
_NAME_COMPONENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+")


def name_component(raw: str) -> str:
    """``raw`` as one name a substrate accepts — a Docker container name, a log file's name — when a
    workload id is not one already (a chat id carries whatever session the client sent). Unchanged
    when valid, so every id the control plane mints today keeps its name; otherwise each run of other
    characters becomes ``-`` and a hash of ``raw`` is appended, so two ids never share a name. Never
    contains ``/`` and never starts with ``.``."""
    if _NAME_COMPONENT.fullmatch(raw):
        return raw
    base = re.sub(r"[^a-zA-Z0-9_.-]+", "-", raw).strip("-_.")
    digest = hashlib.sha256(raw.encode()).hexdigest()[:10]
    return f"{base}-{digest}" if base else f"w-{digest}"
