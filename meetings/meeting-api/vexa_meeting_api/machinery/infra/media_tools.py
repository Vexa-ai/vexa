"""The environment ffmpeg and ffprobe run in: where programs, home and temporary files are, and the
language."""
import os

_NAMES = ("PATH", "HOME", "TMPDIR", "LANG")


def media_tool_env() -> dict[str, str]:
    return {name: os.environ[name] for name in _NAMES if name in os.environ}
