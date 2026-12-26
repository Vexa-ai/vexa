"""Run the API with the cloud agent beside it, for the people named in LIVE_AGENT_PEOPLE.

  python -m core.api.runs.agent      from the image's /app, or brain/ in a checkout
"""
import os
from pathlib import Path

from core.api.runs.agent.start import session_workers, start

if __name__ == "__main__":
    os.environ.setdefault("BRAIN_SCHEMA_SEQ", Path("core/sql/steps/ledger").read_text().split()[-2])
    from core.api.request import context
    from core.api.server import app
    context.SESSION_WORKERS = session_workers()
    app.main(on_worker=start)
