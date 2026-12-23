"""Lite carries one copy of the library the meetings services share, importable by each of them."""
from __future__ import annotations

import re
import runpy
from pathlib import Path

LITE = Path(__file__).resolve().parents[1]
SERVICES = {"admin-api": "/app/admin-api/src", "runtime": "/app/runtime/src",
            "meeting-api": "/app/meeting-api/src", "gateway": "/app/gateway/src"}


def test_each_meetings_service_finds_its_own_source_first_and_the_library_after_it():
    supervisord = (LITE / "supervisord.conf").read_text()
    for name, source in SERVICES.items():
        section = supervisord.split(f"[program:{name}]", 1)[1].split("\n[", 1)[0]
        (path,) = re.findall(r'PYTHONPATH="([^"]*)"', section)
        assert path == f"{source}:/app/shared"
    copies = re.findall(r"^COPY meetings/shared/library/(\S+) (\S+)$", (LITE / "Dockerfile.lite").read_text(), flags=re.M)
    assert copies == [("vexa_shared", "/app/shared/vexa_shared")]


def test_the_runtime_launcher_reads_the_runtimes_files_from_the_first_entry():
    source = runpy.run_path(str(LITE / "bin" / "vexa-runtime"))["runtime_source"]
    assert source({"PYTHONPATH": "/app/runtime/src:/app/shared"}) == "/app/runtime/src"
    assert source({}) == "/app/runtime/src"
