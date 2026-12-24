"""What a bundle is made of: the names it may hold, a recording, and a bundle once it is read."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

CONTRACT = "meeting-bundle.v1"
#: 1.1 adds the optional `meeting.context` and removes join/invite tokens from text parts.
FORMAT_VERSION = "1.1"
FORMAT_MAJOR = 1
MEDIA_CONTENT_TYPES = {
    ("audio", "webm"): "audio/webm",
    ("video", "webm"): "video/webm",
    ("audio", "wav"): "audio/wav",
    ("video", "wav"): "audio/wav",
    ("audio", "mkv"): "audio/x-matroska",
    ("video", "mkv"): "video/x-matroska",
    ("audio", "mp4"): "audio/mp4",
    ("video", "mp4"): "video/mp4",
}
# The path grammar is the schema's EntryPath, compiled once and applied to every entry NAME.
ENTRY_PATH = re.compile(
    r"^(meeting\.json|transcript\.json|annotations\.json|notes\.md"
    r"|media/[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(webm|wav|mkv|mp4)"
    r"|workspace/([A-Za-z0-9_][A-Za-z0-9._ -]{0,127}/){0,15}[A-Za-z0-9_][A-Za-z0-9._ -]{0,127})$"
)
ROLE_FOR = (("meeting.json", "meeting"), ("transcript.json", "transcript"),
             ("annotations.json", "annotations"), ("notes.md", "notes"))


@dataclass
class MediaBlob:
    """One recording. Written: ``data`` holds its bytes. Read from an archive: ``data`` is None,
    ``size`` is its verified length, and ``load()`` inflates it — again hash-checked — only when the
    importer stores it."""
    path: str
    type: str
    format: str
    duration_seconds: Optional[float]
    data: Optional[bytes] = None
    size: int = 0
    loader: Optional[Callable[[], bytes]] = field(default=None, repr=False, compare=False)

    @property
    def content_type(self) -> str:
        return MEDIA_CONTENT_TYPES[(self.type, self.format)]

    @property
    def length(self) -> int:
        return len(self.data) if self.data is not None else self.size

    def load(self) -> bytes:
        if self.data is not None:
            return self.data
        if self.loader is None:
            raise ValueError(f"{self.path!r} carries neither bytes nor a loader")
        return self.loader()


@dataclass
class ParsedBundle:
    manifest: dict
    meeting: dict
    transcript: dict
    annotations: dict
    media: list = field(default_factory=list)          # [MediaBlob]
    workspace: list = field(default_factory=list)      # [(path, bytes)]
    notes_page: Optional[str] = None                   # notes.md, the meeting's page

    @property
    def bundle_id(self) -> str:
        return self.manifest["bundle_id"]
