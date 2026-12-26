"""`make probe SURFACE=lite` mints its key with the running container's own admin key when the shell gives none,
and no admin key is ever on a command line.

probe.sh runs from a copy of its place in the tree. A stand-in for docker writes down its arguments and runs the
command it is given here, as if inside the container: there, stand-ins for cat and curl answer like a Lite whose
admin-api takes only the key in /run/vexa/admin-token, sent as a header on curl's standard input (`-H @-`). A
stand-in for the journey prints the key it got.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

LITE = Path(__file__).resolve().parents[2]
DOCKER = """#!/bin/sh
printf '%s\\n' "$*" >> "$ARGV_LOG"
[ "$1" = exec ] || exit 1
shift
[ "$1" = -i ] && shift
[ "$1" = vexa-lite ] || exit 1
shift
PATH="$INSIDE:$PATH" exec "$@"
"""
CAT = """#!/bin/sh
[ "$1" = /run/vexa/admin-token ] && { echo the-containers-key; exit 0; }
exec /bin/cat "$@"
"""
CURL = """#!/bin/sh
printf '%s\\n' "$*" >> "$ARGV_LOG"
case "$*" in *"/health"*) printf 200; exit 0;; esac
header=""
case "$*" in *"-H @-"*) header="$(cat)";; esac
[ "$header" = "X-Admin-API-Key: the-containers-key" ] || { echo '{"detail":"Invalid admin token"}'; exit 0; }
case "$*" in *"/tokens"*) echo '{"token":"probe-key"}';; *) echo '{"id":7}';; esac
"""


def _probe(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess, str]:
    lite = tmp_path / "meetings" / "shared" / "deploy" / "lite"
    lite.mkdir(parents=True)
    shutil.copy(LITE / "probe.sh", lite / "probe.sh")
    journey = tmp_path / "shared" / "checks" / "probe" / "journey.sh"
    journey.parent.mkdir(parents=True)
    journey.write_text('#!/bin/sh\necho "journey with $VEXA_API_KEY"\n')
    host, inside = tmp_path / "host", tmp_path / "inside"
    host.mkdir()
    inside.mkdir()
    (host / "docker").write_text(DOCKER)
    (inside / "cat").write_text(CAT)
    (inside / "curl").write_text(CURL)
    for script in (lite / "probe.sh", journey, host / "docker", inside / "cat", inside / "curl"):
        script.chmod(0o755)
    argv_log = tmp_path / "argv"
    r = subprocess.run([str(lite / "probe.sh")], capture_output=True, text=True, timeout=60,
                       env={"PATH": f"{host}:{os.environ['PATH']}", "INSIDE": str(inside),
                            "ARGV_LOG": str(argv_log), **env})
    return r, argv_log.read_text() if argv_log.exists() else ""


def test_with_no_admin_key_in_the_shell_the_probe_uses_the_containers(tmp_path):
    r, argv = _probe(tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "journey with probe-key"
    assert "the-containers-key" not in argv, "the admin key is on a command line"


def test_an_admin_key_from_the_shell_is_sent_as_given_and_off_the_command_line(tmp_path):
    r, argv = _probe(tmp_path, ADMIN_TOKEN="another-key")
    assert r.returncode == 1 and "could not create/find the probe user" in r.stderr
    assert "another-key" not in argv, "the admin key is on a command line"
    r, argv = _probe(tmp_path / "given", ADMIN_TOKEN="the-containers-key")
    assert r.returncode == 0 and r.stdout.strip() == "journey with probe-key"
    assert "the-containers-key" not in argv
