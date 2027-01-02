"""e2e/runner.py · the broker's side of the production test-account runner (e2e_account.Runner), through the Kubernetes API of the
cluster both run in: the requests the runner picks up and the answers it leaves (the platform chart's test-accounts step).

Where: one namespace, VEXA_BROKER_E2E_NAMESPACE, where this broker's own service account may only create a ConfigMap e2e-req-<id>
and get or delete a Secret e2e-key-<id> (the runner release's Role and admission policies; no list, no watch, no other kind).
Unset: from_env answers None, and every end-to-end ask is refused e2e_off.

The API: https://$KUBERNETES_SERVICE_HOST:$KUBERNETES_SERVICE_PORT (the pod's own), checked against the cluster's CA
(VEXA_BROKER_E2E_CA_FILE), with the service account's projected token read from its file at each call (VEXA_BROKER_E2E_TOKEN_FILE).
No proxy from the environment, no redirect. The token is in no log line, answer or error.

A request: ConfigMap e2e-req-<id> (<id> 32 lowercase hex), exactly the label vexa.ai/e2e-request=v1, data exactly {id, op:
create|delete, test_person_ref: the test person's id}: nothing of the owner's, no meeting link. 409 (already made under this id:
a retry of the same ask) is the same as made.
An answer: Secret e2e-key-<id>, labelled vexa.ai/e2e-answer=v1 and vexa.ai/e2e-person=<this test person>, data
exactly {key, user_id} or exactly {refused}. It is read once and deleted at once, before it is checked (the runner deletes any left
after 10 minutes); the key goes to the caller in memory only. {refused}, or anything that is not an answer: Refused.
"""
from __future__ import annotations

import base64
import json
import re
import ssl
from typing import Optional

import httpx

from ..connections.grants import Failed, Refused
from ..obs import log_event

TOKEN_FILE = "/var/run/secrets/kubernetes.io/serviceaccount/token"
CA_FILE = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
TIMEOUT = 10.0                          # seconds for one question to the runner
MAX_BODY = 65536                                                # an answer is a few hundred bytes: more is never read
_ID = re.compile(r"[0-9a-f]{32}")
_REF = re.compile(r"[0-9a-f][0-9a-f-]{6,61}[0-9a-f]")          # the runner's own test_person_ref check
_NS = re.compile(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?")
_HOST = re.compile(r"[0-9A-Za-z.-]{1,253}|[0-9a-fA-F:]{2,39}")
_PORT = re.compile(r"[1-9][0-9]{0,4}")
_USER = re.compile(r"[1-9][0-9]{0,18}")
_KEY = re.compile(r"[\x21-\x7e]{8,4096}")
_LATER = (401, 408, 429)                                        # a token rotated meanwhile, a timeout, a limit: ask again later


class KubeRunner:
    def __init__(self, base: str, namespace: str, token_file: str, ca_file: str, client: Optional[httpx.Client] = None):
        self.base, self.ns, self.token_file, self.ca_file = base, namespace, token_file, ca_file
        self._client = client

    # -- the Runner ------------------------------------------------------------------------------
    def ask_create(self, rid: str, person: str) -> None:
        self._ask("create", rid, person)

    def ask_delete(self, rid: str, person: str) -> None:
        self._ask("delete", rid, person)

    def reply(self, rid: str, person: str) -> Optional[tuple[int, str]]:
        if not (isinstance(rid, str) and _ID.fullmatch(rid) and isinstance(person, str) and _REF.fullmatch(person)):
            raise Refused("e2e_bad_reply")
        path = "/api/v1/namespaces/%s/secrets/e2e-key-%s" % (self.ns, rid)
        st, doc = self._send("GET", path)
        if st == 404:
            return None
        if st != 200:
            self._later(st)
            raise Refused("e2e_bad_reply")
        try:
            dst, _ = self._send("DELETE", path)                 # at once, whatever it holds
        except Failed:
            dst = 0
        if dst not in (200, 202, 404):
            log_event("e2e_answer_not_deleted", level="warning", fields={"status": dst})   # the runner's 10-minute tidy deletes it
        return _answer(doc, person)

    # -- the API ---------------------------------------------------------------------------------
    def _ask(self, op: str, rid: str, person: str) -> None:
        if not (isinstance(rid, str) and _ID.fullmatch(rid) and isinstance(person, str) and _REF.fullmatch(person)):
            raise Refused("e2e_bad_ask")
        body = {"apiVersion": "v1", "kind": "ConfigMap",
                "metadata": {"name": "e2e-req-" + rid, "labels": {"vexa.ai/e2e-request": "v1"}},
                "data": {"id": rid, "op": op, "test_person_ref": person}}
        st, _ = self._send("POST", "/api/v1/namespaces/%s/configmaps" % self.ns, body)
        if st in (200, 201, 202, 409):
            return
        self._later(st)
        log_event("e2e_ask_refused", level="warning", fields={"op": op, "status": st})
        raise Refused("e2e_runner_refused")

    @staticmethod
    def _later(st: int) -> None:
        if st in _LATER or st >= 500:
            raise Failed("e2e_runner_unreachable", 30)

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(verify=ssl.create_default_context(cafile=self.ca_file), timeout=TIMEOUT,
                                        follow_redirects=False, trust_env=False)
        return self._client

    def _send(self, method: str, path: str, body: Optional[dict] = None) -> tuple[int, object]:
        try:
            with open(self.token_file, encoding="ascii") as f:
                headers = {"Authorization": "Bearer " + f.read().strip(), "Accept": "application/json"}
        except (OSError, UnicodeDecodeError):
            raise Failed("e2e_runner_unreachable", 60) from None
        content = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            content = json.dumps(body, separators=(",", ":")).encode()
        try:
            with self._http().stream(method, self.base + path, headers=headers, content=content) as r:
                got, over = bytearray(), False
                for chunk in r.iter_bytes():
                    got += chunk
                    if len(got) > MAX_BODY:
                        over = True
                        break
                status = r.status_code
        except (httpx.HTTPError, ssl.SSLError, OSError):
            raise Failed("e2e_runner_unreachable", 30) from None
        finally:
            headers.clear()
        try:
            doc = None if over else json.loads(bytes(got))
        except ValueError:
            doc = None
        finally:
            got[:] = b""
        return status, doc


def _answer(doc, person: str) -> tuple[int, str]:
    """an answer Secret -> (user id, key); Refused for a refusal or anything that is not exactly an answer for this person"""
    meta = doc.get("metadata") if isinstance(doc, dict) else None
    labels = meta.get("labels") if isinstance(meta, dict) else None
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(labels, dict) or labels.get("vexa.ai/e2e-answer") != "v1" \
            or labels.get("vexa.ai/e2e-person") != person or not isinstance(data, dict):
        raise Refused("e2e_bad_reply")
    if set(data) == {"refused"}:
        raise Refused("e2e_runner_refused")
    if set(data) != {"key", "user_id"} or not all(isinstance(v, str) for v in data.values()):
        raise Refused("e2e_bad_reply")
    try:
        user = base64.b64decode(data["user_id"], validate=True).decode("ascii")
        key = base64.b64decode(data["key"], validate=True).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        raise Refused("e2e_bad_reply") from None
    if not _USER.fullmatch(user) or not _KEY.fullmatch(key):
        raise Refused("e2e_bad_reply")
    return int(user), key


def from_env(broker, env) -> Optional[KubeRunner]:
    """VEXA_BROKER_E2E_NAMESPACE set: the runner through the pod's own Kubernetes API; unset: None (off)"""
    ns = (env.get("VEXA_BROKER_E2E_NAMESPACE") or "").strip()
    if not ns:
        return None
    host = (env.get("KUBERNETES_SERVICE_HOST") or "").strip()
    port = (env.get("KUBERNETES_SERVICE_PORT") or "443").strip()
    if not _NS.fullmatch(ns) or not _HOST.fullmatch(host) or not _PORT.fullmatch(port):
        raise ValueError("VEXA_BROKER_E2E_NAMESPACE (a namespace's name) needs the pod's Kubernetes API (KUBERNETES_SERVICE_HOST)")
    if ":" in host:
        host = "[%s]" % host
    return KubeRunner("https://%s:%s" % (host, port), ns, (env.get("VEXA_BROKER_E2E_TOKEN_FILE") or TOKEN_FILE).strip(),
                      (env.get("VEXA_BROKER_E2E_CA_FILE") or CA_FILE).strip())
