"""What a read of a recording's bytes asks for: the range, and the name of the saved file."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException


def attachment_name(rec: dict, mf: dict) -> str:
    """The filename a ``?download=1`` read is saved under: ``meeting-<id>-<date>-<type>.<ext>``.

    Built only from server-owned fields (ids, the recording's ``created_at`` date and the media
    file's own ``format``), never from anything the caller sent, so the header cannot be steered.
    The extension is the real container's; an unknown format falls back to ``bin`` rather than
    lying about what the bytes are."""
    fmt = str(mf.get("format") or "")
    ext = fmt if fmt.isalnum() and len(fmt) <= 8 else "bin"
    kind = "video" if mf.get("type") == "video" else "audio"
    date = str(rec.get("created_at") or "")[:10]
    date_part = f"-{date}" if len(date) == 10 and date[4] == "-" and date[7] == "-" and \
        date.replace("-", "").isdigit() else ""
    return f"meeting-{int(rec['meeting_id'])}{date_part}-{kind}.{ext}"


def parse_range(range_header: Optional[str], total: int) -> Optional[tuple[int, int]]:
    """Parse an HTTP ``Range: bytes=start-end`` header against a known total size.

    Returns the resolved INCLUSIVE ``(start, end)`` byte offsets, or ``None`` when there is no
    range / it is not a byte range we honor (caller serves the full 200 body). Raises
    ``HTTPException(416)`` for a syntactically valid but unsatisfiable range. Forms handled:
    ``bytes=start-end``, ``bytes=start-`` (to EOF), ``bytes=-suffix`` (last N bytes); a multi-range
    header (commas) honors only the FIRST range.
    """
    if not range_header:
        return None
    spec = range_header.strip()
    if not spec.lower().startswith("bytes="):
        return None  # only byte ranges; fall back to full body
    spec = spec[len("bytes="):]
    first = spec.split(",", 1)[0].strip()  # multi-range → honor the first
    if "-" not in first:
        return None
    start_s, _, end_s = first.partition("-")
    start_s, end_s = start_s.strip(), end_s.strip()
    try:
        if start_s == "":
            # bytes=-suffix → the last `suffix` bytes
            if end_s == "":
                return None
            suffix = int(end_s)
            if suffix <= 0:
                return None
            start = max(0, total - suffix)
            end = total - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s != "" else total - 1
    except ValueError:
        return None  # unparseable → fall back to full body
    if start < 0:
        return None
    if start >= total:
        # Syntactically valid but unsatisfiable → 416 with Content-Range: bytes */total.
        raise HTTPException(
            status_code=416,
            detail="Requested range not satisfiable",
            headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
        )
    end = min(end, total - 1)  # clamp to the last byte
    if end < start:
        return None  # e.g. bytes=5-3 → ignore, serve full body
    return start, end
