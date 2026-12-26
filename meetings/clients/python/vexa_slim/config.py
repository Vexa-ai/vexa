"""Config — gateway URL + API key, the only two things the client needs to reach the edge.

The default gateway is a local stack's. No secret is committed here: an untracked `.env.local` beside this
package may carry the key; only `login` writes it.
"""
from __future__ import annotations

import os
from pathlib import Path

DEFAULT_GATEWAY = "http://127.0.0.1:18056"
ENV_FILE = Path(__file__).resolve().parents[1] / ".env.local"


def load_env() -> None:
    """Seed GATEWAY_URL / VEXA_API_KEY / VEXA_BOT_API_KEY from `.env.local` if unset."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def gateway_url() -> str:
    raw = os.environ.get("GATEWAY_URL", DEFAULT_GATEWAY)
    return raw.replace("ws://", "http://").replace("wss://", "https://").rstrip("/")


def api_key() -> str:
    return os.environ.get("VEXA_API_KEY") or os.environ.get("VEXA_BOT_API_KEY") or ""


def save_key(key: str) -> None:
    """Write VEXA_API_KEY into `.env.local`, keeping its other lines."""
    lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []
    lines = [ln for ln in lines if not ln.startswith("VEXA_API_KEY=")] + [f"VEXA_API_KEY={key}"]
    ENV_FILE.write_text("\n".join(lines) + "\n")
    ENV_FILE.chmod(0o600)
