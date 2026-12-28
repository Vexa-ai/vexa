"""Run the API with the cloud agent beside it, for the people named in LIVE_AGENT_PEOPLE.

  python -m core.api.agent      from the image's /app, or brain/ in a checkout
"""
from core.api.agent.start import session_workers, start

if __name__ == "__main__":
    from core.api.request import context
    from core.api.server import app
    context.SESSION_WORKERS = session_workers()
    app.main(on_worker=start)
