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


#: Answers like a machine whose old MinIO container is stopped, and writes down every `docker run`.
STOPPED = """#!/bin/sh
case "$*" in
  "inspect -f {{.State.Running}} p-minio-1") echo false ;;
  "inspect -f {{.State.Running}} p-minio-migrate") echo true ;;
  "inspect -f {{.Config.Image}} p-minio-1") echo minio/minio:old ;;
  "run "*) printf '%s\\n' "$@" >> "$RAN" ;;
esac
exit 0
"""


def test_the_messages_say_what_a_temporary_minio_writes_on_the_old_volume(tmp_path):
    """A temporary MinIO mounts the old volume writable and runs on it as any MinIO server does: the messages
    promise only what the script itself does there, which is write and delete nothing."""
    docker = tmp_path / "docker"
    docker.write_text(STOPPED)
    docker.chmod(0o755)
    ran = tmp_path / "ran"
    given = {name: "x" for name in (
        "LEGACY_ACCESS_KEY", "LEGACY_SECRET_KEY", "LEGACY_BUCKET",
        "TARGET_ENDPOINT", "TARGET_ACCESS_KEY", "TARGET_SECRET_KEY", "TARGET_BUCKET")}
    r = subprocess.run([str(SCRIPT)], capture_output=True, text=True, env={
        **given, "PATH": f"{tmp_path}:{os.environ['PATH']}", "RAN": str(ran),
        "NETWORK": "p_vexa", "LEGACY_VOLUME": "p_minio-data", "LEGACY_CONTAINER": "p-minio-1",
        "STORAGE_VOLUME": "p_storage-data", "RUN_IMAGE": "vexaai/vexa-meeting-api:v1", "RUN_PYTHON": "python",
        "TOOLS_DIR": str(SCRIPT.parent), "NAME_PREFIX": "p", "RETRY_HINT": "make migrate-storage"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "p_minio-data:/data" in ran.read_text().splitlines(), "the temporary MinIO mounts the old volume writable"
    assert "only read" not in r.stdout
    assert "No object" not in r.stdout and "metadata" not in r.stdout
    assert "The copy wrote and deleted nothing in the old volume" in r.stdout and "keeps its own files" in r.stdout
