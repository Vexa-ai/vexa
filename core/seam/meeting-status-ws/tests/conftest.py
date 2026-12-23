"""L3 SEAM wiring: put BOTH services' `src` trees AND the gateway's own test-fakes dir on sys.path so
this one venv can import the REAL producer (`vexa_meeting_api.outputs.transcripts.create_app`) and the REAL consumer
(`gateway.run_multiplex`) in-process, and REUSE the gateway's injected fakes (FakeRedis pub/sub +
FakeAuthorizer) verbatim. Import direction is preserved: the seam imports each service; neither service
imports the seam.
"""
from __future__ import annotations

import sys
from pathlib import Path


def _repo_root() -> Path:
    # the repository root (the dir that holds meetings/gateway and meetings/meeting-api)
    rel = Path("meetings") / "gateway"
    for parent in Path(__file__).resolve().parents:
        if (parent / rel).is_dir():
            return parent
    raise FileNotFoundError("repository root (with meetings/gateway) not found")


_ROOT = _repo_root()
_PATHS = [
    _ROOT / "meetings" / "gateway",
    _ROOT / "meetings" / "shared" / "library",
    _ROOT / "meetings" / "gateway" / "tests",   # FakeRedis / FakeAuthorizer
    _ROOT / "meetings" / "meeting-api",
    _ROOT / "meetings" / "shared" / "library",
]
for p in _PATHS:
    sp = str(p)
    if sp not in sys.path:
        sys.path.insert(0, sp)
