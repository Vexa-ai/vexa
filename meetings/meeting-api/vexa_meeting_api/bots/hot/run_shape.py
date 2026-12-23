"""What one launch runs, once resolved: the code by artifact, the values, and the two hashes it is known by."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

IMAGE = "image"                 # the bot's own code: no bundle
KINDS = ("join", "capture")     # the bundles a rollout can name


@dataclass
class Run:
    """One variant (or the default), resolved: the code by artifact, the values held to their bounds."""

    name: str
    code: dict                       # {"join": (version, artifact) | None, "capture": ...}; None: the image's
    join_policy: dict
    settings: dict
    settings_by_language: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        """Names exactly this code and these values under this name: what a launch is recorded by."""
        what = {"name": self.name, "join_policy": self.join_policy, "settings": self.settings,
                **({"settings_by_language": self.settings_by_language} if self.settings_by_language else {}),
                **{k: self.code[k][1]["sha256"] if self.code[k] else IMAGE for k in KINDS}}
        return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16]

    @property
    def content(self) -> str:
        """The run's code and values without its name. Two variants that differ only in name or match
        have the same content: what the automatic stop holds."""
        return content_sha256({k: self.code[k][1]["sha256"] if self.code[k] else IMAGE for k in KINDS},
                              self.join_policy, self.settings, self.settings_by_language)

    @property
    def is_image(self) -> bool:
        """Nothing hot at all: no bundle and no value."""
        return not (self.join_policy or self.settings or self.settings_by_language or any(self.code.values()))


def content_sha256(bundles: dict, join_policy: dict, settings: dict, settings_by_language: dict) -> str:
    """SHA-256 of the canonical JSON (sorted keys, no white space, UTF-8) of a run's bundles, by kind, and its values."""
    what = {"bundles": bundles, "values": {"join_policy": join_policy or {}, "settings": settings or {},
                                           "settings_by_language": settings_by_language or {}}}
    return hashlib.sha256(json.dumps(what, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


# the bot's own image and values: no configuration is sent
IMAGE_RUN = Run(IMAGE, {k: None for k in KINDS}, {}, {})
