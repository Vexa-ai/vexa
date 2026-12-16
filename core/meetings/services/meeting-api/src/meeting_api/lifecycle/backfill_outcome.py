"""Re-derive ``service_provenance.transcription_outcome`` on meetings frozen ``failed`` over a transcript (16 Dec 2026).

Until the ``partial`` outcome, any bot-reported STT fault (one refused chunk in a call with hundreds of segments) or a failed
terminal finalize froze ``failed``. This tool finds the meetings whose provenance says ``failed`` and whose ``segments_captured``
is above 0, and re-derives the outcome with the same function the lifecycle now uses (``partial`` or ``served``), keeping the
old value in ``service_provenance.transcription_outcome_was`` and the time in ``transcription_outcome_rederived_at``. Nothing else
on the row changes. No webhook is sent; billing already rated these runs and is not touched.

DRY by default: it reads and prints what it would change, and writes nothing.

    python -m meeting_api.lifecycle.backfill_outcome                 # dry run: prints each meeting it would change
    python -m meeting_api.lifecycle.backfill_outcome --write --founder-yes <id>   # only with the founder's yes (customer data)

It reads the database the service reads (DATABASE_URL, else DB_*). ``--write`` updates one row at a time under a row lock,
re-checking that the row still says ``failed`` with segments > 0, so a row the lifecycle changed in between is skipped.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .provenance import transcription_outcome_of


def rederive(data: Dict[str, Any], at: str) -> Optional[Dict[str, Any]]:
    """The new ``meeting.data`` for a row frozen ``failed`` over a transcript, or ``None`` when this row is not one."""
    if not isinstance(data, dict):
        return None
    prov = data.get("service_provenance")
    if not isinstance(prov, dict) or prov.get("transcription_outcome") != "failed":
        return None
    now = transcription_outcome_of(prov.get("transcription_provider"), data)
    if now not in ("partial", "served"):
        return None   # really no transcript (or disabled): failed stays
    out = dict(data)
    out["service_provenance"] = dict(prov, transcription_outcome=now, transcription_outcome_was="failed",
                                     transcription_outcome_rederived_at=at)
    return out


_SELECT = """
SELECT id, data FROM meetings
WHERE data->'service_provenance'->>'transcription_outcome' = 'failed'
  AND COALESCE(NULLIF(data->>'segments_captured', ''), '0') ~ '^[0-9]+$'
  AND (data->>'segments_captured')::bigint > 0
ORDER BY id
"""


async def _run(write: bool, founder_yes: Optional[str]) -> int:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from ..__main__ import _database_url

    at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    engine = create_async_engine(_database_url())
    changed = skipped = 0
    try:
        async with engine.connect() as conn:
            rows = (await conn.execute(text(_SELECT))).all()
        for mid, data in rows:
            new = rederive(data, at)
            if new is None:
                skipped += 1
                continue
            print(json.dumps({"meeting_id": mid, "segments_captured": data.get("segments_captured"),
                              "stt_fault": bool(data.get("stt_fault")),
                              "transcript_finalize_failed": bool(data.get("transcript_finalize_failed")),
                              "was": "failed", "now": new["service_provenance"]["transcription_outcome"]}))
            if not write:
                changed += 1
                continue
            new["service_provenance"]["backfill_founder_yes"] = founder_yes
            async with engine.begin() as conn:
                cur = (await conn.execute(text("SELECT data FROM meetings WHERE id = :id FOR UPDATE"), {"id": mid})).scalar()
                fresh = rederive(cur, at)
                if fresh is None:
                    skipped += 1
                    continue
                fresh["service_provenance"]["backfill_founder_yes"] = founder_yes
                await conn.execute(text("UPDATE meetings SET data = CAST(:d AS jsonb) WHERE id = :id"),
                                   {"d": json.dumps(fresh), "id": mid})
            changed += 1
    finally:
        await engine.dispose()
    print(json.dumps({"mode": "write" if write else "dry-run", "would_change" if not write else "changed": changed,
                      "skipped": skipped}))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--write", action="store_true", help="change the rows; only with the founder's yes")
    p.add_argument("--founder-yes", help="the id of the founder's yes, kept on every row written")
    a = p.parse_args(argv)
    if a.write and not a.founder_yes:
        raise SystemExit("backfill_outcome: --write needs --founder-yes; nothing read, nothing written")
    return asyncio.run(_run(a.write, a.founder_yes))


if __name__ == "__main__":
    sys.exit(main())
