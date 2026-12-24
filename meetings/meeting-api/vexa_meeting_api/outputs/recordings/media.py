"""The media a bot records, and what each format is served and stored as."""
from __future__ import annotations

#: The media a bot uploads as recording chunks, and their formats: an audio stream (WAV, or Opus in
#: WebM), the video capture (WebM, Matroska or MP4). Both are path segments of a chunk's object key, so
#: only these values reach one; the upload route refuses anything else before it reads the body.
RECORDING_MEDIA_TYPES = ("audio", "video")

RECORDING_MEDIA_FORMATS = ("wav", "webm", "mkv", "mp4")

# Media content types (parent ``recording_codec._media_content_type``, reduced to the core set).
_CONTENT_TYPES = {"webm": "video/webm", "wav": "audio/wav", "jsonl": "application/x-ndjson",
                  "txt": "text/plain; charset=utf-8"}


def content_type_of(media_format: str) -> str:
    return _CONTENT_TYPES.get(media_format, "application/octet-stream")


def media_content_type(mf: dict) -> str:
    media_format = mf.get("format", "webm")
    if media_format == "wav":
        return "audio/wav"
    if media_format == "webm":
        return "audio/webm" if mf.get("type") == "audio" else "video/webm"
    return "application/octet-stream"
