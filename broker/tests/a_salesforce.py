"""A stand-in for Salesforce with a partner's package in it, as the contract between us says: the sign-in, the records and every way it says no. All made up.

`answers(request)` serves an httpx.MockTransport. What shall go wrong is said beforehand: `next_answers`, `ends_the_tokens`, `loses_the_next_renewal`."""
from __future__ import annotations

import json
import urllib.parse
from collections import deque

import httpx

API = "/services/apexrest/heron/vexa/v1"
LOGIN, SANDBOX, THEIRS = "login.salesforce.com", "test.salesforce.com", "heron.my.salesforce.com"
OF_A_MEETING = ("attendees", "recaps", "actions")


class Salesforce:
    def __init__(self, org=THEIRS, person="anna@heron.example.test"):
        self.org, self.person = org, person
        self.records: dict = {}                      # {(type, id): what was sent last}
        self.needs_a_yes: set = set()                # types whose records wait for the person there
        self.accepts = ["meetings", "attendees", "recaps", "actions"]
        self.next_answers: deque = deque()           # (status, headers, body), given before anything is done
        self.asked: list = []                        # (host, method, path, body)
        self.good, self.renews, self.used, self.count = "", "", set(), 0
        self.lose = False

    def ends_the_tokens(self): self.good = ""

    def loses_the_next_renewal(self): self.lose = True

    def gives(self) -> dict:
        self.count += 1
        self.used.add(self.renews)
        self.good, self.renews = "access-%d" % self.count, "refresh-%d" % self.count
        return {"access_token": self.good, "refresh_token": self.renews, "instance_url": "https://" + self.org, "token_type": "Bearer", "scope": "api refresh_token",
                "id": "https://login.salesforce.com/id/00D000000000001AAA/005000000000001AAA", "issued_at": "1893456000000"}

    def answers(self, request: httpx.Request) -> httpx.Response:
        host, path = request.headers["host"], request.url.path
        self.asked.append((host, request.method, path, request.content.decode()))
        if path == "/services/oauth2/token": return self._token(host, dict(urllib.parse.parse_qsl(request.content.decode())))
        if host != self.org: return httpx.Response(404, json=[{"errorCode": "NOT_FOUND"}])
        if self.next_answers:
            status, headers, body = self.next_answers.popleft()
            return httpx.Response(status, headers=headers, json=body)
        if not self.good or request.headers.get("authorization") != "Bearer " + self.good:
            return httpx.Response(401, json=[{"errorCode": "INVALID_SESSION_ID", "message": "Session expired or invalid"}])
        status, body = self._package(request.method, path.removeprefix(API).strip("/").split("/"), json.loads(request.content or b"{}"))
        return httpx.Response(status, json=body)

    def _token(self, host, form):
        if host not in (LOGIN, SANDBOX, self.org): return httpx.Response(404, json={})
        if form["grant_type"] == "authorization_code": return httpx.Response(200, json=self.gives()) if form.get("code_verifier") else httpx.Response(400, json={"error": "invalid_grant"})
        if form["refresh_token"] != self.renews:                     # one that was used before ends the living one as well
            self.good = self.renews = ""
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "expired access/refresh token"})
        given = self.gives()
        if self.lose:
            self.lose = False
            raise httpx.ReadTimeout("the answer got lost")
        return httpx.Response(200, json=given)

    def _package(self, method, path, body):
        if path == ["config"] and method == "GET": return 200, {"accepts": self.accepts, "creates_events": "yes", "retention_days": 0}
        if path == ["connection"] and method == "POST":
            return 200, {"org_id": "00D000000000001AAA", "user_id": "005000000000001AAA", "user_email": self.person, "package_version": "0.2.0"}
        if len(path) != 2 or method not in ("PUT", "DELETE"): return 404, {"message": "There is no such call."}
        kind, id = path
        if method == "DELETE":
            self.records.pop((kind, id), None)
            return 200, {"result": "deleted"}
        if "updated_at" not in body: return 400, {"message": "updated_at is missing."}
        if kind not in self.accepts: return 200, {"result": "failed", "reason": "switched_off", "message": "Your admin has switched this off."}
        meeting = id if kind == "recaps" else body.get("meeting_id")
        if kind in OF_A_MEETING and ("meetings", meeting) not in self.records:
            return 200, {"result": "failed", "reason": "meeting_unknown", "message": "Send the meeting first."}
        if kind in self.needs_a_yes: return 200, {"result": "queued", "message": "Accept this in Salesforce."}
        had = self.records.get((kind, id))
        if had and had["updated_at"] > body["updated_at"]: return 200, {"result": "stale"}
        self.records[kind, id] = body
        return 200, {"result": "filed", "salesforce_id": "00U000000000001AAA", "salesforce_url": "https://%s/00U000000000001AAA" % self.org}
