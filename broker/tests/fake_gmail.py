"""A recording fake Gmail for the brain's Gmail calls: an httpx transport over an in-memory
mailbox. Every request that reaches it is recorded (method, host, path, query, body), so a test
can assert that nothing but the allowed calls ever left the broker. No network, no real token."""
from __future__ import annotations

import base64
import json
from urllib.parse import parse_qs

import httpx


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class FakeGmail:
    def __init__(self):
        self.requests: list[dict] = []
        self.history_id = 500
        self.messages: dict[str, dict] = {}
        self.history: list[dict] = []
        self.drafts: list[dict] = []
        self.expired_cursor_below = 0
        self.fail_next: int | None = None       # answer this status once
        self.timeout_next = False

    def add(self, mid: str, *, sender="customer@example.test", subject="Hello", body="Hi there",
            auth_results=("mx.google.com; spf=pass smtp.mailfrom=example.test; dmarc=pass",)):
        self.history_id += 1
        headers = [{"name": "Authentication-Results", "value": v} for v in auth_results]
        headers += [{"name": "From", "value": sender}, {"name": "To", "value": "info@example.test"},
                    {"name": "Subject", "value": subject}, {"name": "Message-ID", "value": f"<{mid}@example.test>"}]
        self.messages[mid] = {"id": mid, "threadId": "t" + mid, "labelIds": ["INBOX"], "historyId": str(self.history_id),
                              "payload": {"mimeType": "text/plain", "headers": headers, "body": {"data": b64(body)}}}
        self.history.append({"id": str(self.history_id), "messagesAdded": [{"message": {"id": mid}}]})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.timeout_next:
            self.timeout_next = False
            raise httpx.ReadTimeout("fake timeout", request=request)
        path = request.url.path
        query = parse_qs(request.url.query.decode())
        self.requests.append({"method": request.method, "host": request.url.host, "path": path,
                              "query": query, "body": request.content.decode() if request.content else ""})
        if self.fail_next:
            code, self.fail_next = self.fail_next, None
            return httpx.Response(code, json={"error": {"code": code}})
        if request.headers.get("authorization") != "Bearer fake-access":
            return httpx.Response(401, json={})
        me = "/gmail/v1/users/me"
        if request.method == "GET" and path == me + "/profile":
            return httpx.Response(200, json={"emailAddress": "info@example.test", "historyId": str(self.history_id)})
        if request.method == "GET" and path == me + "/history":
            start = int(query["startHistoryId"][0])
            if start < self.expired_cursor_below:
                return httpx.Response(404, json={})
            rows = [h for h in self.history if int(h["id"]) > start]
            return httpx.Response(200, json={"history": rows, "historyId": str(self.history_id)})
        if request.method == "GET" and path == me + "/messages":
            return httpx.Response(200, json={"messages": [{"id": m} for m in self.messages]})
        if request.method == "GET" and path.startswith(me + "/messages/"):
            m = self.messages.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=m) if m else httpx.Response(404, json={})
        if request.method == "POST" and path == me + "/drafts":
            payload = json.loads(request.content)
            did = "d%d" % (len(self.drafts) + 1)
            self.drafts.append({"id": did, **payload})
            return httpx.Response(200, json={"id": did, "message": {"id": "m" + did, "threadId": payload["message"].get("threadId", "tnew")}})
        return httpx.Response(404, json={})
