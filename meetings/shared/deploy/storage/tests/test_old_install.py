"""An installation from a release with MinIO stops before the new, empty storage is made (old-install.sh)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2]
SCRIPT = DEPLOY / "storage" / "old-install.sh"
#: What 0.13.0 and 0.13.1 shipped in .env.example, after `make up` has made the missing keys.
OLD_ENV = "DB_PASSWORD=postgres\nMINIO_ENDPOINT=minio:9000\nMINIO_BUCKET=vexa\n"
DATABASE, OLD, NEW = "p_postgres-data", "p_minio-data", "p_storage-data"


@pytest.fixture
def start(tmp_path):
    def run(env: str, *volumes: str, **more):
        (tmp_path / "docker").write_text("#!/bin/sh\nprintf '%s\\n' " + " ".join(volumes) + "\n")
        (tmp_path / "docker").chmod(0o755)
        (tmp_path / ".env").write_text(env)
        return subprocess.run([str(SCRIPT), str(tmp_path / ".env"), OLD, NEW, "make copy", "make up"],
                              capture_output=True, text=True,
                              env={"PATH": f"{tmp_path}:/usr/bin:/bin", "DATABASE_VOLUME": DATABASE, **more})
    return run


def test_an_installation_of_0_13_0_stops_with_both_steps(start):
    r = start(OLD_ENV, DATABASE, OLD)
    assert r.returncode == 1
    for said in ("rotate-db-password", OLD, "make copy", "MINIO_ENDPOINT=storage:9000", "make up OLD_RECORDINGS=leave"):
        assert said in r.stdout


def test_leaving_the_recordings_does_not_leave_the_published_password(start):
    r = start(OLD_ENV, DATABASE, OLD, OLD_RECORDINGS="leave")
    assert r.returncode == 1 and "DB_PASSWORD" in r.stdout and "MinIO" not in r.stdout
    assert start(OLD_ENV.replace("=postgres", "=made"), DATABASE, OLD, OLD_RECORDINGS="leave").returncode == 0


@pytest.mark.parametrize("env, volumes", [
    ("DB_PASSWORD=made\n", ()),                                                       # a new installation
    ("DB_PASSWORD=made\n", (DATABASE, NEW)),                                          # one that never had MinIO
    ("DB_PASSWORD=made\n", (DATABASE, OLD, NEW)),                                     # the new storage is in use
    ("DB_PASSWORD=made\nS3_ENDPOINT=https://s3.example.com\n", (DATABASE, OLD)),      # recordings elsewhere
    ("DB_PASSWORD=made\nMINIO_ENDPOINT=s3.example.com:443\n", (DATABASE, OLD)),
    ("DB_PASSWORD=postgres\n", ()),                                                   # no data yet: postgres itself refuses it
])
def test_the_others_start(start, env, volumes):
    r = start(env, *volumes)
    assert (r.returncode, r.stdout) == (0, "")


def test_both_makefiles_ask_before_anything_starts():
    lite = (DEPLOY / "lite" / "Makefile").read_text()
    needs = re.search(r"^up: (.*)$", lite, flags=re.M).group(1).split()
    assert needs.index("old-recordings") < needs.index("storage-up")
    compose = (DEPLOY / "compose" / "Makefile").read_text()
    for target, first in (("up", "$(COMPOSE) pull"), ("dev", "$(COMPOSE) up -d --build")):
        recipe = re.search(rf"^{target}:\n((?:\t.*\n)+)", compose, flags=re.M).group(1)
        assert recipe.index("mint-dev-env.sh") < recipe.index("_old_install") < recipe.index(first)
    rotate = re.search(r"^rotate-db-password:\n((?:\t.*\n)+)", compose, flags=re.M).group(1)
    assert rotate.index("_old_install") < rotate.index("$(COMPOSE) up -d --no-build\n")
