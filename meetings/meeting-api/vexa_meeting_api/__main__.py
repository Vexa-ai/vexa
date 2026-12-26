"""`python -m vexa_meeting_api`: read the configuration, make the production app, serve it.

`uvicorn vexa_meeting_api.__main__:app` resolves the same app.
"""
from __future__ import annotations

import os


def main() -> None:
    """Serve the production app on HOST:PORT at LOG_LEVEL."""
    import uvicorn

    from vexa_meeting_api.boot.wiring import build_production_app
    from vexa_meeting_api.machinery.infra.declared_settings import settings

    uvicorn.run(
        build_production_app(),
        host=os.getenv("HOST", "0.0.0.0"),
        port=settings.integer("PORT", 8080),
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )


def __getattr__(name: str):
    # Made on first touch, so importing this module opens no database, Redis or object store.
    if name == "app":
        from vexa_meeting_api.boot.wiring import build_production_app

        return build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    main()
