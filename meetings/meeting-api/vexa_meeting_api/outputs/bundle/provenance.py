"""Where an imported meeting came from, as written in its annotations, and how the same bundle
is recognised when it is imported again."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.outputs.bundle.archive import ParsedBundle
from vexa_meeting_api.outputs.bundle.ports import BundleMeetings

#: Annotation key holding the bundle's id. Flat, so a containment filter finds it on any store.
BUNDLE_ID_KEY = "imported_bundle_id"
#: Annotation key holding the source's ids. They survive nowhere else on the new meeting.
PROVENANCE_KEY = "imported_from"
#: The source name on the imported transcript and its session.
SOURCE = "bundle"


def provenance(parsed: ParsedBundle) -> dict:
    """``{bundle_id, source_deployment_id, source_meeting_id, exported_at, platform,
    native_meeting_id, source_status, participants}``, participants capped at 100."""
    manifest, meeting = parsed.manifest, parsed.meeting
    return {
        "bundle_id": parsed.bundle_id,
        "source_deployment_id": manifest["source"]["deployment_id"],
        "source_meeting_id": manifest["source"]["meeting_id"],
        "exported_at": manifest["exported_at"],
        "platform": meeting["platform"],
        "native_meeting_id": meeting.get("native_meeting_id"),
        "source_status": meeting["status"],
        "participants": meeting["participants"][:100],
    }


def annotations_for_import(parsed: ParsedBundle) -> dict:
    """The bundle's own metadata with ``PROVENANCE_KEY`` and ``BUNDLE_ID_KEY`` added."""
    return {**parsed.annotations["metadata"], PROVENANCE_KEY: provenance(parsed), BUNDLE_ID_KEY: parsed.bundle_id}


async def find_duplicate(store: BundleMeetings, user_id: int, bundle_id: str) -> Optional[int]:
    """The caller's own meeting this bundle was already imported as, if any."""
    rows = await store.list_meetings(user_id, metadata_filter={BUNDLE_ID_KEY: bundle_id})
    own = [r for r in rows if r.get("shared") is False]
    return own[0]["id"] if own else None
