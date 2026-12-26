"""The three keys with one use each: what Lite gives them when the operator gives none.

MEETING_TOKEN_SECRET signs the token each bot carries, each bot's Redis password is derived from
BOT_REDIS_PASSWORD_SECRET, and the runtime signs its events with RUNTIME_CALLBACK_SECRET. An install that
already runs with an admin key and a runtime key keeps every token, password and signature: the keys take
those values. A new install gets a value of its own for each.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import re
import subprocess
from pathlib import Path

from support import entrypoint

LITE = Path(__file__).resolve().parents[2]
MINTED = re.compile(r"[0-9a-f]{64}")
BOT_KEYS = ("MEETING_TOKEN_SECRET", "BOT_REDIS_PASSWORD_SECRET")
ADMIN, RUNTIME, OWN = "a" * 64, "r" * 64, "o" * 64


def _keys(**given: str) -> dict[str, str]:
    """The values after the entrypoint's own lines that set them, run with ``given`` as the environment."""
    text = entrypoint()
    lines = re.findall(r"^(?:export ADMIN_API_TOKEN=.*|(?:given_admin_token|meeting_token_secret|bot_redis_password_secret"
                       r"|runtime_api_token|runtime_callback_secret)=.*)$", text, flags=re.M)
    assert len(lines) == 6
    show = "\n".join([f'echo "{k}=${k.lower()}"' for k in BOT_KEYS] + [f'echo "{k}=${k}"' for k in
                     ("ADMIN_API_TOKEN", "runtime_api_token", "runtime_callback_secret")])
    run = subprocess.run(["bash", "-euc", "\n".join(lines) + "\n" + show], capture_output=True, text=True, check=True,
                         env={"PATH": "/usr/bin:/bin:/usr/local/bin", **given})
    return dict(line.split("=", 1) for line in run.stdout.splitlines())


def test_an_upgrade_keeps_the_values_the_earlier_release_used():
    for admin in ({"ADMIN_API_TOKEN": ADMIN}, {"ADMIN_TOKEN": ADMIN}):
        keys = _keys(**admin, RUNTIME_API_TOKEN=RUNTIME, MEETING_TOKEN_SECRET="", RUNTIME_CALLBACK_SECRET="")
        assert [keys[k] for k in BOT_KEYS] == [ADMIN, ADMIN]
        assert keys["runtime_callback_secret"] == keys["runtime_api_token"] == RUNTIME


def test_a_new_container_gets_a_value_of_its_own_for_each():
    values = list(_keys().values())
    assert all(MINTED.fullmatch(v) for v in values) and len(set(values)) == 5


def test_a_given_value_is_used_and_equal_values_are_not_refused():
    keys = _keys(ADMIN_API_TOKEN=OWN, MEETING_TOKEN_SECRET=OWN, BOT_REDIS_PASSWORD_SECRET=OWN,
                 RUNTIME_API_TOKEN=OWN, RUNTIME_CALLBACK_SECRET=OWN)
    assert set(keys.values()) == {OWN}
    loader = importlib.machinery.SourceFileLoader("render_supervisord", str(LITE / "bin" / "render-supervisord"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    assert OWN in module.render((LITE / "supervisord.conf").read_text(), *[OWN] * 4)


def _env_after_up(tmp_path: Path, content: str) -> dict[str, str]:
    """The .env after the part of `make up` that settles the admin key, run on ``content``."""
    env = tmp_path / ".env"
    env.write_text(content)
    makefile = (LITE / "Makefile").read_text()
    published = re.search(r"^ADMIN_PUBLISHED := (.*)$", makefile, flags=re.M).group(1)
    part = re.search(r"^\tenvv\(\)[^\n]*\n\tADMIN_TK=.*?^\tesac; \\$", makefile, flags=re.S | re.M).group(0)
    script = (part.replace("$(ADMIN_PUBLISHED)", published).replace("$(ENV_FILE)", str(env)).replace("$$", "$"))
    subprocess.run(["bash", "-euc", script.rstrip("\\")], check=True, capture_output=True)
    return dict(line.split("=", 1) for line in env.read_text().splitlines() if "=" in line)


def test_make_up_gives_them_values_of_their_own_only_with_a_new_admin_key(tmp_path):
    for content in ("ADMIN_TOKEN=\n", "ADMIN_TOKEN=\nMEETING_TOKEN_SECRET=\nBOT_REDIS_PASSWORD_SECRET=\n"):
        env = _env_after_up(tmp_path, content)
        values = [env["ADMIN_TOKEN"], *(env[k] for k in BOT_KEYS)]
        assert all(MINTED.fullmatch(v) for v in values) and len(set(values)) == 3
    kept = _env_after_up(tmp_path, f"ADMIN_TOKEN={ADMIN}\nMEETING_TOKEN_SECRET=\n")
    assert kept == {"ADMIN_TOKEN": ADMIN, "MEETING_TOKEN_SECRET": ""}
    given = _env_after_up(tmp_path, f"ADMIN_TOKEN=\nMEETING_TOKEN_SECRET={OWN}\n")
    assert given["MEETING_TOKEN_SECRET"] == OWN and MINTED.fullmatch(given["BOT_REDIS_PASSWORD_SECRET"])
