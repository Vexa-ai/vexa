"""A profile on the wire: ``{"files": [{"path", "data": <base64>}]}``, read whole or refused whole."""
from __future__ import annotations

import base64
import binascii
import json

from fastapi import HTTPException, Request

from vexa_meeting_api.bots.session_profile.errors import InvalidSessionProfile
from vexa_meeting_api.bots.session_profile.profile import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_TOTAL_BYTES,
    profile_path_refusal,
)


def parse_profile_upload(raw: bytes) -> list[tuple[str, bytes]]:
    """The ``(path, bytes)`` pairs of a body, or InvalidSessionProfile. Every entry is exactly a path
    and its data (no link targets, modes or other fields), every path a profile path named once, every
    file and the whole within the limits. One bad entry refuses the body, so an invalid body writes
    nothing. A valid one goes to a bot account in one put of the whole profile; to the deployment's store
    it is written file by file, so a store that fails part way leaves the files written before it, and
    files of the earlier session that this body does not name stay."""
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise InvalidSessionProfile("the body is not JSON") from None
    if not isinstance(body, dict) or set(body) != {"files"}:
        raise InvalidSessionProfile('the body must be exactly {"files": [...]}')
    files = body["files"]
    if not isinstance(files, list) or not files:
        raise InvalidSessionProfile("files must be a non-empty list")
    if len(files) > MAX_FILES:
        raise InvalidSessionProfile(f"{len(files)} files exceed the limit of {MAX_FILES}")
    max_encoded = ((MAX_FILE_BYTES + 2) // 3) * 4
    out: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    total = 0
    for i, entry in enumerate(files):
        if not isinstance(entry, dict) or set(entry) != {"path", "data"}:
            raise InvalidSessionProfile(
                f"entry {i} must be exactly a path and its data (a link, a mode or any other field is refused)")
        path, data = entry["path"], entry["data"]
        reason = profile_path_refusal(path)
        if reason:
            raise InvalidSessionProfile(f"entry {i} ({path!r}) {reason}")
        if path in seen:
            raise InvalidSessionProfile(f"entry {i} ({path!r}) is named twice")
        seen.add(path)
        if not isinstance(data, str):
            raise InvalidSessionProfile(f"entry {i} ({path!r}) data must be a base64 string")
        if len(data) > max_encoded:
            raise InvalidSessionProfile(f"entry {i} ({path!r}) is larger than {MAX_FILE_BYTES} bytes")
        try:
            blob = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise InvalidSessionProfile(f"entry {i} ({path!r}) data is not base64") from None
        if len(blob) > MAX_FILE_BYTES:
            raise InvalidSessionProfile(f"entry {i} ({path!r}) is larger than {MAX_FILE_BYTES} bytes")
        total += len(blob)
        if total > MAX_TOTAL_BYTES:
            raise InvalidSessionProfile(f"the files exceed {MAX_TOTAL_BYTES} bytes together")
        out.append((path, blob))
    return out


async def read_capped(request: Request, cap: int, *, what: str) -> bytes:
    """The request body, or 413 naming ``what`` as soon as the declared or the streamed size passes ``cap``."""
    too_large = HTTPException(status_code=413, detail=f"the {what} body is larger than {cap} bytes")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > cap:
            raise too_large
    return bytes(body)


def files_body(files: list[tuple[str, bytes]]) -> dict:
    """Profile files as the body a restoring bot reads."""
    return {"files": [{"path": p, "data": base64.b64encode(d).decode("ascii")} for p, d in files]}
