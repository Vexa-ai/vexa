"""Stand · STAND ONLY. What a real deployment's credential broker answers, as fixed answers, on a stand that runs no broker.

A real deployment runs brain-api with BRAIN_BROKER set, and GET /api/connections is the broker's list of the signed-in person's
connections (credential-broker.v1 ConnectionList: {connections: [...]}). A stand runs no broker, so the core answers that path
from the declared /api/* routes (server.py at_api -> web_route) and, with nothing declared, 404s: the Shell's Settings page then
fails to load. This package declares the empty list there, signed in or out.

It lives under shared/stand/fixtures/dev-stand, never brain/packages: only shared/stand/fixtures/dev-stand/seed.py installs it, so a real deployment
(which installs brain/packages) never has it. On a brain where the broker is on, the route is never read (server.py connect).
"""
from pkg import Declaration, Package


class NoConnections(Declaration):
    key = "web.route:GET /api/connections"
    value = {"answer": {"status": 200, "body": {"connections": []}}, "signed_out": {"status": 200, "body": {"connections": []}}}


package = Package("Stand", "1.0.0", uses={"Base": "^1.4.0"})
