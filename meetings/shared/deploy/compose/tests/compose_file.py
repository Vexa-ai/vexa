"""The compose file, read a service at a time (offline)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
COMPOSE = ROOT / "meetings" / "shared" / "deploy" / "compose" / "docker-compose.yml"


def _service(name: str) -> str:
    """One service block, as text — the same line-wise read `gate:config-contract` uses."""
    lines = COMPOSE.read_text().split("\n")
    start = next(i for i, l in enumerate(lines) if l.rstrip() == f"  {name}:")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i][:3].strip() and not lines[i].startswith("   ") and lines[i].strip():
            end = i
            break
    return "\n".join(lines[start:end])


def _env(block: str, key: str) -> str:
    (value,) = re.findall(rf"^\s+- {key}=(.*)$", block, flags=re.M)
    return value.strip()
