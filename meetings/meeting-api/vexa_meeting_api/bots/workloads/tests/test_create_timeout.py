"""A create gives up on a slow runtime before the gateway gives up on this service."""
import re
from pathlib import Path

import httpx
import pytest

from vexa_meeting_api.bots.workloads.http import HttpRuntimeClient

GATEWAY = Path(__file__).parents[5] / "gateway/vexa_gateway/forward/http.py"
FORWARD = re.compile(r"^FORWARD_BUDGET_S(?:\s*:\s*\w+)?\s*=\s*([\d.]+)", re.M)


async def test_a_create_waits_less_than_the_gateway_does():
    if not GATEWAY.exists():
        pytest.skip("the gateway's source is not beside this service (an image of meeting-api alone)")
    found = FORWARD.search(GATEWAY.read_text())
    assert found, "the gateway's FORWARD_BUDGET_S is not where this test reads it"
    asked = {}

    def answer(request: httpx.Request) -> httpx.Response:
        asked.update(request.extensions["timeout"])
        return httpx.Response(201, json={"workloadId": "w", "state": "running"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer), timeout=99) as client:
        await HttpRuntimeClient(client, "http://runtime").create_workload({"workloadId": "w"})

    assert max(asked.values()) <= float(found.group(1)) - 5
