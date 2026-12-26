"""The check of a booted Lite (live/program_environments.py) names every stray holder of a secret, and not itself."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

LIVE = Path(__file__).resolve().parents[1] / "live" / "program_environments.py"
BOTS = ("MEETING_TOKEN_SECRET", "BOT_REDIS_PASSWORD_SECRET")
RUNTIME = ("RUNTIME_API_TOKEN", "RUNTIME_CALLBACK_SECRET")
#: pid: (parent, the secrets it holds). supervisord is 1, the runtime 44, meeting-api 45 with a helper.
BOOTED = {1: (0, ()), 43: (1, ()), 44: (1, RUNTIME), 45: (1, RUNTIME + BOTS), 60: (45, RUNTIME + BOTS)}


@pytest.fixture
def check(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("program_environments", LIVE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def run(more: dict) -> tuple[int, str]:
        for pid, (parent, keys) in {**BOOTED, **more}.items():
            (tmp_path / str(pid)).mkdir()
            (tmp_path / str(pid) / "stat").write_text(f"{pid} (a (b) c) S {parent} 1 1")
            (tmp_path / str(pid) / "environ").write_text("".join(f"{key}=x\0" for key in ("PATH", *keys)))
        monkeypatch.setattr(module, "PROC", str(tmp_path))
        monkeypatch.setattr(module, "programs", lambda: {43: "admin-api", 44: "runtime", 45: "meeting-api"})
        code = module.main()
        return code, capsys.readouterr().err
    return run


@pytest.mark.parametrize("started", [
    {113: (0, BOTS)},                                        # this check
    {120: (0, BOTS), 121: (120, BOTS), 122: (121, BOTS)},    # a health check: a shell with children
])
def test_what_docker_exec_starts_is_not_part_of_lite(check, started):
    assert check(started) == (0, "")


@pytest.mark.parametrize("pid, parent, who", [
    (1, 0, "pid 1 (no supervised program)"),
    (71, 1, "pid 71 (no supervised program)"),
    (43, 1, "admin-api"),
    (70, 43, "admin-api"),
    (72, 44, "runtime"),                                     # a bot
])
def test_any_other_holder_is_named(check, pid, parent, who):
    code, said = check({pid: (parent, BOTS)})
    assert code == 1 and said.count(who) == 2, said


def test_a_bot_that_holds_the_runtimes_own_token_is_named(check):
    code, said = check({72: (44, RUNTIME)})
    assert code == 1 and said.count("held by ['runtime']") == 2, said
