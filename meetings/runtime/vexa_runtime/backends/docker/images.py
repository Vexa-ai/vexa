"""Makes sure an image is on the host before a container is created from it: the engine's create call never
pulls.
"""
from __future__ import annotations

import logging
from urllib.parse import quote

from vexa_runtime.backends.docker.engine import Engine

logger = logging.getLogger("vexa_runtime.backends.docker.images")


def ensure_image(engine: Engine, target: str) -> str:
    """Ensure ``target`` (the agent-worker image) is PRESENT on the daemon, PULLING it from its
    registry when absent. The daemon's create API never implicit-pulls, and the compose
    ``agent-worker`` service is a build-only profile that ``up``/``pull`` skip — so on a
    published-images deployment nothing else ever fetches this image.

    This REPLACES the pre-0.12.0 tag ALIAS that re-tagged the agent-api image under this name:
    the worker is a DIFFERENT build (claude-code + node + the ``worker`` package —
    core/agent/worker/Dockerfile), so aliasing agent-api bytes made every dispatch die with
    ``No module named worker`` and left an impostor local tag masquerading as the published image.

    Idempotent (no-op when ``target`` is already local — the compose-built ``:dev`` path).
    FAIL-VISIBLE: if the pull fails, ``target`` is still returned so the spawn fails loudly with
    ``No such image: <target>`` — never silently running the wrong bytes. Never raises."""
    if not target:
        return target
    try:
        if engine.image_exists(target):
            return target  # already local (built or previously pulled) — no-op
        repo, _, tag = target.partition(":")
        logger.info("worker image %s not present locally; pulling", target)
        r = engine.request(
            "POST",
            f"/images/create?fromImage={quote(repo, safe='')}&tag={quote(tag or 'latest', safe='')}",
            timeout=600,
        )
        # /images/create streams pull progress and can report errors mid-stream with a 200 —
        # only a re-check of the local store proves the pull landed.
        if r.status_code == 200 and engine.image_exists(target):
            logger.info("worker image pulled: %s", target)
            return target
        logger.error(
            "worker image %s could not be pulled (%s): %s — agent dispatch will fail with "
            "'No such image' until it is pulled or built (docker compose build agent-worker)",
            target, r.status_code, r.text.strip()[:300],
        )
    except Exception as e:  # noqa: BLE001 — image ensure must NEVER break the boot
        logger.error(
            "worker image %s pull errored: %s — agent dispatch will fail until it is present",
            target, e,
        )
    return target
