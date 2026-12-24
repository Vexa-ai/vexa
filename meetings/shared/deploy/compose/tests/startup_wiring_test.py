"""What the first start, the readiness proof and the bots' settings lean on in docker-compose.yml
(offline — no stack, no docker)."""
from __future__ import annotations

import re

import conftest
from compose_file import COMPOSE, _service


def _default_services() -> list[str]:
    """The blocks of the services a plain `up` starts: those behind no profile."""
    services = COMPOSE.read_text().split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    blocks = [_service(name) for name in re.findall(r"^  ([\w-]+):\s*$", services, flags=re.M)]
    return [b for b in blocks if not re.search(r"^    profiles:", b, flags=re.M)]


def test_postgres_is_healthy_only_once_it_answers_over_tcp():
    """On the first start the image runs a temporary server for its init scripts, on the Unix socket
    only, and then stops it. A check over the socket passes against that one, and the services that
    waited for it lose their connection."""
    check = _service("postgres").split("    healthcheck:\n", 1)[1].split("    volumes:\n", 1)[0]
    assert "pg_isready -h 127.0.0.1 " in check, check
    assert "      start_period: 60s\n" in check, "initdb must not use up the retries"


def test_the_readiness_proof_pins_every_port_a_default_service_publishes():
    """A port left out is taken from .env, where a developer's running stack already holds it."""
    published = {name for block in _default_services()
                 for name in re.findall(r'^      - "127\.0\.0\.1:\$\{(\w+):-\d+\}:\d+"', block, flags=re.M)}
    assert {"POSTGRES_HOST_PORT", "API_GATEWAY_HOST_PORT"} <= published
    assert published <= set(conftest._stack_env()), published - set(conftest._stack_env())


def test_the_switch_of_the_raw_copy_reaches_both_services_that_decide_and_is_in_the_example_file():
    """admin-api answers whether a bot keeps the raw sound, and meeting-api decides when admin-api does not answer."""
    for service in ("admin-api", "meeting-api"):
        assert "      - VEXA_CAPTURE_SIGNAL_DEFAULT=${VEXA_CAPTURE_SIGNAL_DEFAULT:-}\n" in _service(service), service
    assert "\nVEXA_CAPTURE_SIGNAL_DEFAULT=\n" in (COMPOSE.parent / ".env.example").read_text()


def test_the_transcription_hints_reach_the_runtime_and_default_to_nothing():
    runtime = _service("runtime")
    for name in ("BOT_STT_HOTWORDS", "BOT_STT_PROMPT"):
        assert f"      - {name}=${{{name}:-}}\n" in runtime
