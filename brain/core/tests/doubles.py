"""Stand-ins for what is outside the API: they answer at once, keep what was asked of them, and can be told to be away or to refuse.
Used by tests; the API itself never imports this file."""

import io
import urllib.error


class Answer(io.BytesIO):
    """an open HTTP answer"""
    def __init__(self, status=200, body=b"", headers=None): super().__init__(body); self.status, self.headers = status, headers or {}


class FakeDoor:
    """A service at an address. answers(request) gives (status, body) or an Answer; `away` True: nobody there"""
    def __init__(self, answers=lambda request: (200, b"{}")): self.answers, self.away, self.asked = answers, False, []

    def open(self, request, timeout):
        self.asked.append(request)
        if self.away: raise urllib.error.URLError("nobody there")
        said = self.answers(request)
        a = said if hasattr(said, "read") else Answer(*said)
        if getattr(a, "status", 200) >= 300: raise urllib.error.HTTPError(request.full_url, a.status, "refused", a.headers, a)
        return a
