"""Lite has no database inside it: the start refuses an unset DB_HOST rather than wait on localhost."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

LITE = Path(__file__).resolve().parents[2]
DATABASE = LITE / "boot" / "database.sh"


def _resolve(**env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", f'. "{DATABASE}"; resolve_database; echo "started $DB_HOST"'],
                          env={"PATH": "/usr/bin:/bin", "DB_PASSWORD": "a" * 64, **env},
                          capture_output=True, text=True, timeout=30)


def test_an_unset_database_host_stops_the_start_with_its_reason():
    for env in ({}, {"DB_HOST": ""}):
        r = _resolve(**env)
        assert r.returncode == 1 and "started" not in r.stdout, env
        assert "DB_HOST" in r.stderr


def test_a_given_database_host_is_used():
    r = _resolve(DB_HOST="vexa-lite-postgres")
    assert r.returncode == 0 and r.stdout.strip() == "started vexa-lite-postgres"


def test_the_image_bakes_no_database_host():
    env = (LITE / "Dockerfile.lite").read_text()
    assert re.search(r"^\s+DB_HOST= ", env, flags=re.M), "the image's DB_HOST is set and empty"
