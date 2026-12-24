"""What a run's report adds to its meeting row's ``data``. One rule for the Postgres store and its stand-in."""
from __future__ import annotations

from typing import Any, Dict, Optional

from vexa_meeting_api.meeting.record.retained_context import join_contexts
from vexa_meeting_api.outputs.transcripts.ports import ARTIFACT_DELETION_FIELD, ERASED_FIELDS, meeting_is_erased


def with_run_facts(stored: Dict[str, Any], reported: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """``stored`` with ``reported`` merged over it, key by key, except:

    * a meeting whose artifacts are deleted takes none of the deleted keys back. A run's end is written in
      several steps, each with all the run knows, and the owner may delete the meeting between two of them;
    * who was there is joined, not replaced: a continued meeting is one meeting with several runs."""
    merged = dict(stored)
    kept_out = (*ERASED_FIELDS, ARTIFACT_DELETION_FIELD) if meeting_is_erased(stored) else ()
    for key, value in (reported or {}).items():
        if key in kept_out:
            continue
        merged[key] = join_contexts(stored.get(key), value) if key == "retained_context" else value
    return merged
