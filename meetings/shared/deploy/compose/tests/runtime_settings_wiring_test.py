"""The runtime is handed the settings it declares, and nothing else of the .env.

It holds the Docker socket, and an .env holds the database's password, the admin key and, from an older release, the
agent's model keys. Compose leaves a `- KEY` without a `=` out when the .env does not set it, so the runtime's own
default holds.
"""
from __future__ import annotations

import ast
import json
import re

from compose_file import COMPOSE, _service

RUNTIME = COMPOSE.parents[3] / "runtime" / "vexa_runtime"
DECLARED = {key["key"] for key in json.loads(
    (RUNTIME / "service" / "config.v1.json").read_text())["keys"]}
#: Declared, and not taken from the .env here: what this file settles by itself, and what the Kubernetes and process
#: backends read. DOCKER_HOST is the address Compose itself may use, from outside the container.
NOT_HERE = re.compile(r"RUNTIME_BACKEND|HOST|PORT|POD_NAMESPACE|DOCKER_HOST|BOT_COMMAND|DISCORD_BOT_COMMAND|PROCESS_LOG_DIR"
                      r"|RUNTIME_K8S_\w+|KUBERNETES_\w+|RUNTIME_WORKLOAD_UID_\w+")


def _given() -> list[str]:
    return re.findall(r"^      - ([A-Z][A-Z0-9_]*)(?:=.*)?$", _service("runtime"), flags=re.M)


def test_the_runtime_gets_every_setting_it_declares_and_no_other():
    block = _service("runtime")
    assert "env_file:" not in block
    given = _given()
    assert len(given) == len(set(given))
    assert set(given) == {key for key in DECLARED if not NOT_HERE.fullmatch(key)}


def test_the_runtime_gets_every_setting_it_passes_on_to_a_bot():
    """profiles/deployment.py names them; one the runtime is not given leaves every bot on its default."""
    tree = ast.parse((RUNTIME / "profiles" / "deployment.py").read_text())
    names = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
             and re.fullmatch(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+", node.value)}
    assert {"BOT_SPEAKER_MIN_AUDIO_SEC", "TTS_VOICE", "NEXTCLOUD_BOT_USER", "VEXA_BOT_FAILURE_LOGS"} <= names
    names.discard("VEXA_NODE_NAME")  # Kubernetes fills it in on the Pod itself
    assert {name for name in names if not NOT_HERE.fullmatch(name)} - set(_given()) == set()


def test_no_service_takes_the_whole_env():
    assert "env_file:" not in re.sub(r"#.*", "", COMPOSE.read_text())
