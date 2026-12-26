"""Stand-ins for what is outside the API: they answer at once, keep what was asked of them, and can be told to be slow, away or to
refuse. Used by tests; the API itself never imports this file."""

import io
import urllib.error


class Answer(io.BytesIO):
    """an open HTTP answer"""
    def __init__(self, status=200, body=b"", headers=None): super().__init__(body); self.status, self.headers = status, headers or {}


class FakeDoor:
    """A service at an address. answers(request) gives (status, body) or an Answer; `away` True: nobody there; `slow`: called with the
    timeout before each answer, to move a test's clock"""
    def __init__(self, answers=lambda request: (200, b"{}")): self.answers, self.away, self.slow, self.asked = answers, False, None, []

    def open(self, request, timeout):
        self.asked.append(request)
        if self.slow: self.slow(timeout)
        if self.away: raise urllib.error.URLError("nobody there")
        said = self.answers(request)
        a = said if hasattr(said, "read") else Answer(*said)
        if getattr(a, "status", 200) >= 300: raise urllib.error.HTTPError(request.full_url, a.status, "refused", a.headers, a)
        return a


class FakeOpenWeb:
    """A small internet: hosts (name -> addresses) and pages ((host, target) -> (status, headers, body))"""
    def __init__(self, hosts=None, pages=None): self.hosts, self.pages, self.asked = hosts or {}, pages or {}, []

    def addresses(self, host):
        if host not in self.hosts: raise OSError("no such name")
        return sorted(self.hosts[host])

    def get(self, address, host, target, headers, timeout, sockets):
        self.asked.append((address, host, target))
        status, given, body = self.pages.get((host, target), (404, {}, b""))
        return status, {k.lower(): v for k, v in given.items()}, Answer(status, body)
