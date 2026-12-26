"""What an import would create, shown before anything is written."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.outputs.bundle.archive import ParsedBundle


def preview(parsed: ParsedBundle, duplicate_of: Optional[int]) -> dict:
    """``{bundle_id, format_version, exported_at, source, meeting, segments, speakers, media,
    annotations, handoff, duplicate_of}``.

    ``handoff`` names the workspace files and the notes page. This service does not restore
    them: it keeps neither.
    They are in the preview so it shows the whole bundle."""
    meeting, segs = parsed.meeting, parsed.transcript["segments"]
    handoff = {"workspace_files": len(parsed.workspace), "notes_page": parsed.notes_page is not None}
    return {
        "bundle_id": parsed.bundle_id,
        "format_version": parsed.manifest["format_version"],
        "exported_at": parsed.manifest["exported_at"],
        "source": dict(parsed.manifest["source"]),
        "meeting": {k: meeting[k] for k in ("platform", "native_meeting_id", "title", "status",
                                            "start_time", "end_time", "participants")},
        "segments": len(segs),
        "speakers": sorted({s["speaker"] for s in segs if s.get("speaker")}),
        "media": [{"path": m.path, "type": m.type, "format": m.format, "bytes": m.length,
                   "duration_seconds": m.duration_seconds} for m in parsed.media],
        "annotations": {"metadata_keys": sorted(parsed.annotations["metadata"].keys()),
                        "notes": bool(parsed.annotations.get("notes"))},
        "handoff": handoff,
        "duplicate_of": duplicate_of,
    }
