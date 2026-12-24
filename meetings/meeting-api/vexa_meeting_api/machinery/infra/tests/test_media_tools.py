"""ffmpeg and ffprobe run in a small environment of their own."""
import os

import pytest

from vexa_meeting_api.outputs.recordings import media_metadata
from vexa_meeting_api.outputs.upload import audio


@pytest.mark.parametrize("module", [media_metadata, audio])
@pytest.mark.parametrize("tool", ["ffmpeg", "ffprobe"])
def test_a_media_tool_runs_in_a_small_environment(monkeypatch, tmp_path, module, tool):
    seen = tmp_path / "seen"
    program = tmp_path / tool
    program.write_text(f"#!/bin/sh\nenv > {seen}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("EXAMPLE_SETTING", "1")
    if module is audio:
        audio._run(tool, [], 10)
    else:
        media_metadata._run(tool, [tool], timeout=10, stdout=None)
    names = {line.split("=", 1)[0] for line in seen.read_text().splitlines()}
    # The stand-in is a shell script, and a shell sets these three itself.
    assert names - {"PWD", "SHLVL", "_"} == {"PATH", "HOME", "TMPDIR", "LANG"}
