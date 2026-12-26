"""link_hosts.py · the hosts whose links a calendar change carries, read from the brain core (audit 43).

The broker keeps no host list of its own. One package's installed record names them: the operator's record at a key
(DECLARATION's first half, `installed:<package folder>`) carries `declares: {key: value}` from its compiled release, and
DECLARATION's second half names the key read. The value holds lists of entries, each with `hosts: [host, ...]`; the hosts are
the union of them all, each a bare lowercase hostname, at most HOSTS_MAX (an entry that is not one is left out and logged).

Read as the broker's own identity (VEXA_BROKER_CORE_URL, VEXA_BROKER_CORE_TOKEN_FILE), trusted the way brain-shim.js fixedHubs
trusts a keyed node: the operator's id from GET /v1/health, the node at the operator's key
(core_key_id, core/sql/records/ids.sql) read by id, and used only when the core answers it vouched, written by the operator
(`by`), not ended and of kind Installed. Never found by search, so a lookalike record in another space is never read.
Kept TTL seconds, then read again; a failed read is tried again after RETRY seconds.

Two failures, never confused (a change read without the hosts would move the cursor past a link for good):
* NOT INSTALLED: no core settings, no record of the operator's at the key (404, or not vouched, not the operator's, ended, not
  Installed), no `declares`, no such key or no valid host. Hosts () (calendar_sync keeps no text link, only the provider's own
  video link; fails closed), logged, read again after RETRY seconds. Never a built-in list.
* TRANSIENT: the core unreachable or timing out, a 5xx, a 401 or 403, or an answer that is not what the core answers. Logged; the
  last answer read is served (so a core restart pauses nothing) and the next call reads again. When none was ever
  read, `Transient` is raised: calendar_sync answers a retryable fault, with no cursor and no change.

Imported by calendar_sync alone (held to that by its own check): see TRUST at DECLARATION.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from typing import Optional

import httpx

from ..obs import log_event

#: (record key, declares key): the one place the broker names the declaration it reads; VEXA_CONNECTIONS_LINK_HOSTS_DECLARATION
#: ("<record key>/<declares key>", config.v1.json) overrides it.
#: TRUST: this declaration is read unhashed and unpinned ONLY because all it decides is which calendar links are recorded
#: (`links`, and `video_url` when the provider marks none). It never decides where a key or a request is sent: a host a key
#: goes to, or any service routing, goes through the pinned or hashed rule (connection_pins.v1.json, the seals), never
#: through this declaration or this reader.
DECLARATION = ("installed:platforms", "platforms")
ENV = "VEXA_CONNECTIONS_LINK_HOSTS_DECLARATION"
TTL = 300.0
RETRY = 30.0
HOSTS_MAX = 50
#: a bare lowercase hostname of at least two labels (a lone "com" or "localhost" would match every link under it), each label
#: 1..63 of [a-z0-9-], never starting or ending with a hyphen
HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
#: core_key_id's namespace (core/sql/records/ids.sql)
KEY_NS = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Unread(Exception):
    """not installed: there is no declaration to read; the text says why, in fixed words"""


class Transient(Exception):
    """the declaration could not be read now; asking again may succeed. The text says why, in fixed words"""


def declaration(env) -> tuple:
    """(record key, declares key): DECLARATION, or the override "<record key>/<declares key>"; a malformed one stops the boot"""
    raw = (env.get(ENV) or "").strip()
    if not raw:
        return DECLARATION
    package, _, key = raw.partition("/")
    if not (_NAME.fullmatch(package) and _NAME.fullmatch(key)):
        raise ValueError(ENV + ": <record key>/<declares key>")
    return package, key


def hosts_of(value) -> tuple:
    """the valid hosts of every entry the value lists (a list of entries, or an object whose lists are), first kept, at most
    HOSTS_MAX; each left out is logged"""
    lists = [value] if isinstance(value, list) else [v for v in value.values() if isinstance(v, list)] \
        if isinstance(value, dict) else []
    out: list = []
    bad: list = []
    for entries in lists:
        for entry in entries:
            for h in (entry.get("hosts") if isinstance(entry, dict) else None) or []:
                if isinstance(h, str) and len(h) <= 253 and HOST.fullmatch(h):
                    if h not in out:
                        out.append(h)
                else:
                    bad.append(str(h)[:80])
    if bad:
        log_event("link_hosts_invalid", level="warning", fields={"left_out": bad[:20]})
    if len(out) > HOSTS_MAX:
        log_event("link_hosts_invalid", level="warning", fields={"left_out": out[HOSTS_MAX:][:20],
                                                                 "why": "more than %d" % HOSTS_MAX})
    return tuple(out[:HOSTS_MAX])


def key_id(owner: str, key: str) -> str:
    """the id the core derives for `owner`'s record at `key` (core_key_id: uuid v8 of SHA-256 over the namespace, owner and key)"""
    digest = bytearray(hashlib.sha256(("%s:%s:%s" % (KEY_NS, str(uuid.UUID(owner)), key)).encode()).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(digest)))


def _body(node: dict):
    b = node.get("body")
    try:
        return json.loads(b) if isinstance(b, str) else b
    except ValueError:
        return None


class LinkHosts:
    """`hosts()`: the declared hosts as last read, read again past TTL. Thread-safe; a read happens outside the lock."""

    def __init__(self, base: str, token_file: str, which: tuple = DECLARATION,
                 transport: Optional[httpx.BaseTransport] = None, clock=time.monotonic):
        self.base, self.token_file, self.which = base.rstrip("/"), token_file, which
        self._transport, self._clock = transport, clock
        self._hosts: tuple = ()
        self._until = 0.0
        self._read_once = False                  # a read has answered (hosts, or none declared) since start
        self._lock = threading.Lock()

    def hosts(self) -> tuple:
        with self._lock:
            if self._clock() < self._until:
                return self._hosts
        try:
            got, until = self.read(), TTL
        except Transient as e:
            with self._lock:
                last = self._hosts if self._read_once else None
            log_event("link_hosts_unread", level="warning", fields={"record": self.which[0], "key": self.which[1],
                                                                    "why": str(e), "retry": True,
                                                                    "served": "last read" if last is not None else "none"})
            if last is None:
                raise                            # nothing ever read: the caller answers a retryable fault
            return last                          # a core restart pauses nothing: the last answer, read again next time
        except Unread as e:
            log_event("link_hosts_unread", level="warning", fields={"record": self.which[0], "key": self.which[1],
                                                                    "why": str(e)})
            got, until = (), RETRY
        with self._lock:
            self._hosts, self._until, self._read_once = got, self._clock() + until, True
        return got

    def _get(self, http, path: str, params: dict, missing_ok: bool = False) -> Optional[dict]:
        """the core's JSON object; None for a 404 when missing_ok; Transient for anything else"""
        try:
            token = open(self.token_file, encoding="ascii").read().strip()
        except OSError:
            raise Transient("no core token") from None
        try:
            r = http.get(self.base + path, params=params, headers={"Authorization": "Bearer " + token})
        except httpx.HTTPError:
            raise Transient("core unreachable") from None
        if r.status_code == 404 and missing_ok:
            return None
        if r.status_code != 200:
            raise Transient("core answered %d" % r.status_code)
        try:
            data = r.json()
        except ValueError:
            raise Transient("core answered unreadably") from None
        if not isinstance(data, dict):
            raise Transient("core answered unreadably")
        return data

    def read(self) -> tuple:
        """the hosts the operator's vouched installed record at the key declares; Unread when there is none, Transient when the
        core could not say"""
        record_key, key = self.which
        with httpx.Client(transport=self._transport or httpx.HTTPTransport(), timeout=10, follow_redirects=False,
                          trust_env=False) as http:
            operator = self._get(http, "/v1/health", {}).get("operator")  # type: ignore[union-attr]  # missing_ok is False: a dict
            if not isinstance(operator, str) or not _UUID.fullmatch(operator):
                raise Transient("core names no operator")
            nid = key_id(operator, record_key)
            node = self._get(http, "/v1/node/" + nid, {"facts_limit": 1, "links_limit": 1}, missing_ok=True)
        if node is None:
            raise Unread("no record at the key")
        body = _body(node)
        if (node.get("id") != nid or node.get("vouched") is not True or str(node.get("by")) != operator or node.get("ended")
                or not isinstance(body, dict) or body.get("kind") != "Installed"):
            raise Unread("no vouched record of the operator's at the key")
        declares = body.get("declares")
        if not isinstance(declares, dict) or key not in declares:
            raise Unread("the installed record declares no such key")
        hosts = hosts_of(declares[key])
        if not hosts:
            raise Unread("the declaration names no valid host")
        return hosts


def from_env(env=None) -> Optional[LinkHosts]:
    """a LinkHosts when the core's address and token are set; None otherwise (no hosts: fails closed, logged)"""
    env = os.environ if env is None else env
    which = declaration(env)
    url = (env.get("VEXA_BROKER_CORE_URL") or "").strip()
    token = (env.get("VEXA_BROKER_CORE_TOKEN_FILE") or "").strip()
    if not (url and token) or not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", url):
        log_event("link_hosts_unread", level="warning", fields={"record": which[0], "key": which[1],
                                                                "why": "no core address or token"})
        return None
    return LinkHosts(url, token, which)
