"""A meeting written as one archive. The same input gives the same bytes."""
from __future__ import annotations

import io
import json
import stat
import zipfile
from hashlib import sha256
from typing import Optional

from vexa_meeting_api.outputs.bundle.archive.conform import conform
from vexa_meeting_api.outputs.bundle.archive.parts import CONTRACT, ENTRY_PATH, FORMAT_VERSION, MediaBlob
from vexa_meeting_api.outputs.bundle.archive.text import check_notes, redact_bytes

# A deterministic archive: every entry carries the same stamp, so the same input is the same bytes.
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def write_bundle(
    *,
    meeting: dict,
    transcript: dict,
    annotations: dict,
    media: "list[MediaBlob]",
    bundle_id: str,
    exported_at: str,
    deployment_id: str,
    source_meeting_id: int,
    workspace: "list[tuple[str, bytes]]" = (),
    notes_page: Optional[bytes] = None,
) -> bytes:
    """The archive for one meeting. Deterministic: the same inputs give the same bytes (entries in a
    fixed order, one fixed timestamp), which is what lets the goldens be byte-for-byte."""
    for shape, doc in (("Meeting", meeting), ("Transcript", transcript), ("Annotations", annotations)):
        reason = conform(shape, doc)
        if reason:
            raise ValueError(f"export produced a non-conforming {shape}: {reason}")
    parts: list = [
        ("meeting.json", "meeting", _canonical(meeting), zipfile.ZIP_DEFLATED),
        ("transcript.json", "transcript", _canonical(transcript), zipfile.ZIP_DEFLATED),
        ("annotations.json", "annotations", redact_bytes(_canonical(annotations)), zipfile.ZIP_DEFLATED),
    ]
    if notes_page is not None:
        check_notes(notes_page)
        parts.append(("notes.md", "notes", redact_bytes(notes_page), zipfile.ZIP_DEFLATED))
    for blob in media:
        parts.append((blob.path, "media", blob.data, zipfile.ZIP_STORED))
    for path, data in sorted(workspace):
        if not path.startswith("workspace/") or not ENTRY_PATH.match(path):
            raise ValueError(f"not a workspace path a bundle may hold: {path!r}")
        parts.append((path, "workspace", redact_bytes(data), zipfile.ZIP_DEFLATED))
    manifest = {
        "contract": CONTRACT,
        "format_version": FORMAT_VERSION,
        "bundle_id": bundle_id,
        "exported_at": exported_at,
        "source": {"deployment_id": deployment_id, "meeting_id": int(source_meeting_id)},
        "files": [
            {"path": p, "role": r, "bytes": len(b), "sha256": sha256(b).hexdigest()}
            for p, r, b, _ in parts
        ],
    }
    reason = conform("Manifest", manifest)
    if reason:
        raise ValueError(f"export produced a non-conforming Manifest: {reason}")
    return _zip([("manifest.json", _canonical(manifest), zipfile.ZIP_DEFLATED)]
                + [(p, b, m) for p, _r, b, m in parts])


def write_parts(workspace: "list[tuple[str, bytes]]", notes_page: Optional[bytes]) -> bytes:
    """The workspace tree and the notes page as one deterministic zip — no manifest: it is not a
    bundle, only the two parts the bundle's writer places into one."""
    entries = []
    if notes_page is not None:
        check_notes(notes_page)
        entries.append(("notes.md", notes_page, zipfile.ZIP_DEFLATED))
    for path, data in sorted(workspace):
        if not path.startswith("workspace/") or not ENTRY_PATH.match(path):
            raise ValueError(f"not a workspace path a bundle may hold: {path!r}")
        entries.append((path, data, zipfile.ZIP_DEFLATED))
    return _zip(entries)


def _canonical(doc) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _zip(entries) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data, method in entries:
            info = zipfile.ZipInfo(name, date_time=_ZIP_EPOCH)
            info.compress_type = method
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.create_system = 3
            zf.writestr(info, data)
    return out.getvalue()
