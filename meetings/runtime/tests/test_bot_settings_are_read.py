"""Every setting a bot profile passes on is one that profile's workload reads.

The runtime names the settings (`profiles/deployment.py`) and the bots read them in their own code, so a
name changed on one side alone leaves the operator's value without effect and says nothing.
"""
import re
from pathlib import Path

import pytest

from vexa_runtime import default_registry
from vexa_runtime.profiles import deployment

MEETINGS = Path(__file__).resolve().parents[2]
_SKIPPED = {"node_modules", "dist", "tests", "eval", "mock"}


def _code(package: str, *suffixes: str) -> str:
    """The package's own source, without its tests and its whole-line comments."""
    files = [p for p in (MEETINGS / package).rglob("*")
             if p.suffix in suffixes and not _SKIPPED & set(p.relative_to(MEETINGS).parts)]
    assert files, f"no source found under {package}"
    return "\n".join(line for p in files for line in p.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith(("//", "/*", "*", "#")))


@pytest.fixture()
def every_setting_is_set(monkeypatch):
    """default_registry drops what the deployment left out, so every name it knows gets a value."""
    for name in re.findall(r'"([A-Z][A-Z0-9_]{4,})"', Path(deployment.__file__).read_text(encoding="utf-8")):
        monkeypatch.setenv(name, "1")
    monkeypatch.delenv(deployment.BOT_SECRET_FILE_ENV)    # a host path, not a setting


@pytest.mark.parametrize("profile,package,suffixes", [
    ("meeting-bot", "bot", (".ts", ".sh")),
    ("nextcloud-talk-bot", "bot", (".ts", ".sh")),
    ("discord-bot", "discord-bot", (".py",)),
])
def test_the_workload_reads_each_setting_its_profile_passes_on(every_setting_is_set, profile, package, suffixes):
    given = default_registry().get(profile)
    names = {**given.base_env, **given.locked_env}
    assert len(names) > 1
    code = _code(package, *suffixes)
    assert [n for n in names if not re.search(rf"\b{n}\b", code)] == []
