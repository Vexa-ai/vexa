"""A tool whose domain declares no `forward` is called at the domain's own door, and nowhere else.

The domain's answer reaches the caller as it is, whatever label it carries, and the identity the gateway signed
onto the request stays here: only the gateway may read it.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_register import FLOWS_OPENAPI, MANIFEST
from vexa_mcp import bind, manifest, reentry, register


@pytest.mark.parametrize("label", ["private; class=mail", "none", None])
def test_a_direct_call_reaches_the_domain_alone_and_its_answer_is_passed_on(label):
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"rows": ["one"]}, headers={"x-vexa-privacy": label} if label else {})

    app = FastAPI()
    bound = bind.verify(manifest.assemble([MANIFEST], deployed={"identity", "flows"}), {"flows": FLOWS_OPENAPI})
    register.register(app, bound, {"flows": "http://flows"}, transport=httpx.MockTransport(answer),
                      gateway_url="http://gateway:8000")
    app.add_middleware(reentry.ReentryMiddleware)
    response = TestClient(app).get("/tools/flows_list", headers={
        "X-API-Key": "vxd_worker", "x-vexa-identity": "signed-by-the-gateway"})

    assert (response.status_code, response.json()) == (200, {"rows": ["one"]})
    assert [request.url.host for request in seen] == ["flows"]
    assert "signed-by-the-gateway" not in seen[0].headers.values()
