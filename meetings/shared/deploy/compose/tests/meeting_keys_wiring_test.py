"""The three keys with one use each reach the services that need them, and an upgrade needs none of them set (offline)."""
from __future__ import annotations

import re
import subprocess

from admin_token_wiring_test import EXAMPLE, MINT
from workspace_store_wiring_test import COMPOSE, _env, _service

#: key -> (the services that hold it, the setting whose value earlier releases used for it)
KEYS = {
    "MEETING_TOKEN_SECRET": ({"meeting-api"}, "ADMIN_TOKEN"),
    "BOT_REDIS_PASSWORD_SECRET": ({"meeting-api"}, "ADMIN_TOKEN"),
    "RUNTIME_CALLBACK_SECRET": ({"meeting-api", "runtime"}, "RUNTIME_API_TOKEN"),
}


def _services() -> list[str]:
    text = COMPOSE.read_text()
    body = text[text.index("\nservices:\n"):re.search(r"^(networks|volumes):$", text, flags=re.M).start()]
    return re.findall(r"^  ([a-z0-9-]+):$", body, flags=re.M)


def _values(env_file) -> dict[str, str]:
    return dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", env_file.read_text(), flags=re.M))


def _mint(env_file) -> str:
    return subprocess.run(["bash", str(MINT), str(env_file)], check=True, capture_output=True, text=True).stdout


def test_each_holder_gets_the_key_and_the_earlier_value_when_it_is_unset():
    for key, (holders, earlier) in KEYS.items():
        for service in holders:
            assert _env(_service(service), key) == "${%s:-${%s:-}}" % (key, earlier), (service, key)


def test_no_other_service_is_given_a_key():
    for service in _services():
        block = _service(service)
        for key, (holders, _) in KEYS.items():
            if service in holders:
                continue
            given = re.search(rf"^\s+- {key}=(.*)$", block, flags=re.M)
            assert given is None or given.group(1) == "", (service, key)
            # A service that takes the whole .env must blank the key.
            assert "env_file:" not in block or given is not None, (service, key)


def test_the_example_names_the_keys_without_values():
    values = _values(EXAMPLE)
    assert {values[key] for key in KEYS} == {""}


def test_an_env_of_an_earlier_release_gets_the_values_that_release_used(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ADMIN_TOKEN=an/admin&key\\1   # admin-api auth\nRUNTIME_API_TOKEN=a-runtime-token\n")
    out = _mint(env_file)
    values = _values(env_file)
    assert values["MEETING_TOKEN_SECRET"] == values["BOT_REDIS_PASSWORD_SECRET"] == "an/admin&key\\1"
    assert values["RUNTIME_CALLBACK_SECRET"] == "a-runtime-token"
    assert "an/admin" not in out and "a-runtime-token" not in out
    _mint(env_file)
    assert {k: _values(env_file)[k] for k in KEYS} == {k: values[k] for k in KEYS}, "kept on the next run"


def test_a_new_env_gets_a_value_of_its_own_for_each(tmp_path):
    env_file = tmp_path / ".env"
    _mint(env_file)
    values = _values(env_file)
    own = [values[key] for key in (*KEYS, "ADMIN_TOKEN", "RUNTIME_API_TOKEN")]
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in own) and len(set(own)) == len(own)


def test_equal_values_are_kept(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{key}=one-value\n" for key in KEYS))
    _mint(env_file)
    assert {_values(env_file)[key] for key in KEYS} == {"one-value"}
