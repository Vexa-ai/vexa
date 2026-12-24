"""The copy from MinIO keeps its manifest in the storage volume, which belongs to root (migrate-from-minio.sh)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "migrate-from-minio.sh"
#: Answers like a machine whose old MinIO still runs in the stack's network, and writes down every `docker run`.
DOCKER = """#!/bin/sh
case "$1 $*" in
  "inspect "*State.Running*) echo true ;;
  "inspect "*Networks*) echo "p_vexa " ;;
  "run "*) printf '%s\\n' "$@" > "$RAN"; exit "$COPY_EXIT" ;;
esac
"""


@pytest.fixture
def copy(tmp_path):
    def run(image: str, python: str, copy_exit: int = 0):
        docker = tmp_path / "docker"
        docker.write_text(DOCKER)
        docker.chmod(0o755)
        ran = tmp_path / "ran"
        given = {name: "x" for name in (
            "LEGACY_ACCESS_KEY", "LEGACY_SECRET_KEY", "LEGACY_BUCKET",
            "TARGET_ENDPOINT", "TARGET_ACCESS_KEY", "TARGET_SECRET_KEY", "TARGET_BUCKET")}
        r = subprocess.run([str(SCRIPT)], capture_output=True, text=True, env={
            **given, "PATH": f"{tmp_path}:{os.environ['PATH']}", "RAN": str(ran), "COPY_EXIT": str(copy_exit),
            "NETWORK": "p_vexa", "LEGACY_VOLUME": "p_minio-data", "LEGACY_CONTAINER": "p-minio-1",
            "STORAGE_VOLUME": "p_storage-data", "RUN_IMAGE": image, "RUN_PYTHON": python,
            "TOOLS_DIR": str(SCRIPT.parent), "NAME_PREFIX": "p", "RETRY_HINT": "make migrate-storage"})
        return r, ran.read_text().splitlines()
    return run


@pytest.mark.parametrize("image, python", [
    ("vexaai/vexa-meeting-api:v1", "python"),
    ("vexaai/vexa-lite:v1", "/opt/venvs/meeting/bin/python"),
])
def test_the_copy_runs_as_the_owner_of_the_storage_volume(copy, image, python):
    r, args = copy(image, python)
    assert r.returncode == 0, r.stdout + r.stderr
    options = args[:args.index(image)]
    assert options[options.index("--user") + 1] == "0:0"
    assert "p_storage-data:/srv/vexa-storage" in options
    assert not any(a.startswith("p_minio-data") for a in args), "the old volume is not given to the copy"


def test_a_copy_that_fails_fails_the_step(copy):
    r, _ = copy("vexaai/vexa-meeting-api:v1", "python", copy_exit=1)
    assert r.returncode == 1 and "Nothing was deleted" in r.stdout
