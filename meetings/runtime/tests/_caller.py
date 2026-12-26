"""The keys the tests make the API with, the caller credential they drive the API with, and a client that presents it."""
from fastapi.testclient import TestClient

TOKEN = "runtime-caller-token-for-tests-0123456789abcdef"

CALLBACK_SECRET = "runtime-callback-secret-for-tests-0123456789abcdef"
#: The two keys every app is made with.
KEYS = {"caller_token": TOKEN, "callback_secret": CALLBACK_SECRET}


def caller_client(app) -> TestClient:
    """A TestClient that presents the runtime caller credential on every request."""
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
