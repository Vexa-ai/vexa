"""The Docker engine's socket API. The only file that speaks HTTP to Docker; the image carries no docker
command.
"""
from __future__ import annotations

import os

import requests_unixsocket


def socket_url() -> str:
    """Encode DOCKER_HOST (unix:///var/run/docker.sock) as a requests_unixsocket http+unix URL."""
    raw = os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    path = raw.split("//", 1)[1] if "//" in raw else "/var/run/docker.sock"
    if not path.startswith("/"):
        path = f"/{path}"
    return f"http+unix://{path.replace('/', '%2F')}"


class Engine:
    """One engine at one address. Every caller reads the answer's status itself: what a 404 or a 409 means
    depends on the call."""

    def __init__(self, url: str) -> None:
        self._url = url
        self.session = requests_unixsocket.Session()

    def request(self, method: str, path: str, *, timeout: int = 30, **kw):
        return self.session.request(method, f"{self._url}{path}", timeout=timeout, **kw)

    def image_exists(self, ref: str) -> bool:
        return self.request("GET", f"/images/{ref}/json").status_code == 200
