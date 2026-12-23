"""Run the API with the cloud agent beside it, for the people named in LIVE_AGENT_PEOPLE.

  PYTHONPATH=core/api python -m agent      from the image's /app, or core/brain in a checkout
"""
import os
from pathlib import Path

from agent.start import session_workers, start

if __name__ == "__main__":
    os.environ.setdefault("BRAIN_SCHEMA_SEQ", Path("shared/deploy/SCHEMA_SEQ").read_text().strip())
    import server
    server.SESSION_WORKERS = session_workers()
    server.main(on_worker=start)
