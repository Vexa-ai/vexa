"""The runtime is handed the settings it declares, and nothing else of the .env.

It holds the Docker socket, and an .env holds the database's password, the admin key and, from an older release, the
agent's model keys. Compose leaves a `- KEY` without a `=` out when the .env does not set it, so the runtime's own
default holds.
"""
from __future__ import annotations

import json
import re

from compose_file import COMPOSE, _service

DECLARED = {key["key"] for key in json.loads(
    (COMPOSE.parents[3] / "runtime/vexa_runtime/service/config.v1.json").read_text())["keys"]}
#: Declared, and not taken from the .env here: what this file settles by itself, and what the Kubernetes and process
#: backends read. DOCKER_HOST is the address Compose itself may use, from outside the container.
NOT_HERE = re.compile(r"RUNTIME_BACKEND|HOST|PORT|POD_NAMESPACE|DOCKER_HOST|BOT_COMMAND|DISCORD_BOT_COMMAND|PROCESS_LOG_DIR"
                      r"|RUNTIME_K8S_\w+|KUBERNETES_\w+|RUNTIME_WORKLOAD_UID_\w+")


def test_the_runtime_gets_every_setting_it_declares_and_no_other():
    block = _service("runtime")
    assert "env_file:" not in block
    given = re.findall(r"^      - ([A-Z][A-Z0-9_]*)(?:=.*)?$", block, flags=re.M)
    assert len(given) == len(set(given))
    assert set(given) == {key for key in DECLARED if not NOT_HERE.fullmatch(key)}


def test_no_service_takes_the_whole_env():
    assert "env_file:" not in re.sub(r"#.*", "", COMPOSE.read_text())
