"""`make lite` and its `down` copy what only an older container holds before they remove it.

Up to 0.14 the agent's workspaces (/workspaces) and the Redis store (/var/lib/redis) were in the container and in no
volume. A stand-in `docker` holds one container as a folder and logs what is asked of it.
"""
from __future__ import annotations

import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

LITE = Path(__file__).resolve().parents[2]
SCRIPT = LITE / "keep-old-files.sh"
DOCKER = """#!/bin/bash
echo "$1 $2" >> "$BOX/log"
case "$1" in
  ps) [ -d "$BOX/root" ] && echo vexa-lite; exit 0;;
  inspect) cat "$BOX/mounts";;
  stop) touch "$BOX/stopped";;
  cp)
    path="${2#vexa-lite:}"
    [ -e "$BOX/root$path" ] || { echo "Error response from daemon: Could not find the file $path in container vexa-lite" >&2; exit 1; }
    [ ! -e "$BOX/broken" ] || [ ! -e "$BOX/stopped" ] || { echo "unexpected EOF" >&2; exit 1; }
    tar -C "$BOX/root$(dirname "$path")" -cf - "$(basename "$path")";;
esac
"""


@pytest.fixture
def box(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "docker").write_text(DOCKER)
    (tmp_path / "bin" / "docker").chmod(0o755)
    (tmp_path / "home").mkdir()
    (tmp_path / "mounts").write_text("/var/lib/vexa/state\n")
    return tmp_path


def _container(box, workspaces=True, files=True):
    (box / "root" / "var/lib/redis").mkdir(parents=True)
    (box / "root" / "var/lib/redis/appendonly.aof").write_text("a store")
    if workspaces:
        (box / "root" / "workspaces" / "7").mkdir(parents=True)
        if files:
            (box / "root" / "workspaces" / "7" / "notes.md").write_text("a person's notes")


def _run(box, **env):
    return subprocess.run([str(SCRIPT), "vexa-lite"], capture_output=True, text=True,
                          env={"PATH": f"{box / 'bin'}:/usr/bin:/bin", "BOX": str(box), "HOME": str(box / "home"), **env})


def test_the_files_are_copied_out_and_their_place_is_named(box):
    _container(box)
    r = _run(box)
    assert r.returncode == 0, r.stderr
    [folder] = (box / "home").iterdir()
    assert re.fullmatch(r"vexa-lite-files-\d{8}T\d{6}Z", folder.name) and folder.stat().st_mode & 0o077 == 0
    with tarfile.open(folder / "workspaces.tar") as copied:
        assert copied.extractfile("workspaces/7/notes.md").read() == b"a person's notes"
    assert (folder / "redis.tar").stat().st_mode & 0o077 == 0
    assert str(folder / "workspaces.tar") in r.stdout and str(folder / "redis.tar") in r.stdout
    assert (box / "stopped").exists(), "nothing is copied while the container still writes"


def test_a_folder_of_your_own(box):
    _container(box)
    assert _run(box, KEEP_IN=str(box / "mine")).returncode == 0
    assert (box / "mine" / "workspaces.tar").exists() and not list((box / "home").iterdir())
    again = _run(box, KEEP_IN=str(box / "mine"))
    assert again.returncode == 1 and "already holds a copy" in again.stderr, "an earlier copy is never written over"


def test_a_failed_copy_stops_and_leaves_no_half_file(box):
    _container(box)
    (box / "broken").touch()
    r = _run(box)
    assert r.returncode == 1 and "STOP: could not copy /workspaces" in r.stderr and "was not removed" in r.stderr
    assert not list((box / "home").iterdir())


@pytest.mark.parametrize("case", ["no container", "a 1.0 container", "a volume of your own"])
def test_there_is_nothing_to_copy(box, case):
    if case != "no container":
        _container(box, workspaces=case != "a 1.0 container")
    if case == "a volume of your own":
        (box / "mounts").write_text("/workspaces\n")
    r = _run(box)
    assert (r.returncode, r.stdout) == (0, "") and not list((box / "home").iterdir())
    assert not (box / "stopped").exists()


def test_empty_workspaces_leave_only_the_redis_store(box):
    _container(box, files=False)
    r = _run(box)
    assert r.returncode == 0 and "no file in /workspaces" in r.stdout
    [folder] = (box / "home").iterdir()
    assert [f.name for f in folder.iterdir()] == ["redis.tar"]


def test_no_target_removes_the_app_container_before_the_copy():
    """`up` runs in one shell under `set -e`; `down` has a line of its own, which make stops at."""
    makefile = (LITE / "Makefile").read_text()
    recipes = re.findall(r"^(\w[\w-]*):[^\n=]*\n((?:\t.*\n)+)", makefile, flags=re.M)
    removing = {name: body for name, body in recipes if re.search(r"docker rm -f \$\(APP_CONTAINER\)", body)}
    assert set(removing) == {"up", "down"}
    for name, body in removing.items():
        assert body.index("keep-old-files.sh $(APP_CONTAINER)") < body.index("docker rm -f $(APP_CONTAINER)"), name
        assert "keep-old-files.sh $(APP_CONTAINER) ||" not in body
    assert "set -e;" in removing["up"].split("\n")[0]
