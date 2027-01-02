"""The signed list of the outside: which services may be called and how, as data a person reviewed, read again while the broker runs.

A source is a folder or an https address that holds three kinds of files: `current`, the number of the newest list; `<number>.json`, the
list; `<number>.sig`, base64 of the Ed25519 signature over the sha256 of CONTEXT followed by the list's exact bytes. A list is
{"contract": "broker_pins.v1", "revision": number, "not_after": unix seconds, "connections", "own_oauth_providers", "own_keys"}: each of
the three is the whole document the image ships beside this module. With "off": true in their place the image's own documents run again.

A list is taken when its signature is right, its revision is above the one that runs, it has not ended and ends within a day, its
documents fit, and it keeps every entry of the image's own: a list only adds. Otherwise the last good one goes on, and the log says why.
It is kept in the broker's store before it runs, so a restart brings back neither the image's documents nor an older list.
The end is for the source: a list found there after its end is not taken. The one that runs goes on after its end, and `/ready` says
`stale`. Whoever signs therefore signs the same list again, under the next number, well before. With no source nothing is read.

What a list looks like is in `opened`, and nowhere else.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import socket
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Optional

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ..obs import log_event
from ..store import Record, StoreUnavailable

CONTRACT, CONTEXT = "broker_pins.v1", b"broker_pins.v1\n"
#: the name of a document in a list -> its file in the image
DOCUMENTS = {"connections": "connection_pins.v1.json", "own_oauth_providers": "own_oauth_providers.v1.json", "own_keys": "own_keys.json"}
#: the public key a deployment uses when it names none of its own; an image without this file has none
IMAGE_KEY = Path(__file__).with_name("signed_list.key.pem")
KEPT = "outside-list"
MAX_BYTES = 1024 * 1024                 # of a list. A longer one is not taken, and the one before goes on
MAX_LIFE = 24 * 3600                    # seconds: a list that ends later than a day from now is not taken, so it has to be signed anew each day
#: a whole answer comes within this, however slowly its pieces do: the thread that reads it also ends keys
MAX_SECONDS = 20
_NUMBER = re.compile(rb"[1-9][0-9]{0,8}")
#: a document -> what puts it in place; it raises ValueError when the document does not fit, before anything changes
Reader = Callable[[dict], Callable[[], None]]


class Listed(NamedTuple):
    revision: int
    not_after: int
    documents: Optional[dict]                   # None: the image's own


def public_key(path) -> Ed25519PublicKey:
    """The key of a PEM file; OSError or ValueError when there is none."""
    key = serialization.load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("not an Ed25519 public key")
    return key


def of_image() -> dict:
    """The image's own documents, as a list names them."""
    return {name: json.loads(IMAGE_KEY.with_name(file).read_text(encoding="utf-8")) for name, file in DOCUMENTS.items()}


def digest(raw: bytes) -> bytes:
    """What is signed for these bytes: the context keeps a signature of this key from meaning anything else."""
    return hashlib.sha256(CONTEXT + raw).digest()


def _once(pairs: list) -> dict:
    """a JSON object, refused when it names a key twice: two readers could then read two lists"""
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("a name stands twice")
    return dict(pairs)


def opened(raw: bytes) -> Listed:
    """The list these bytes hold, or ValueError; each document is checked by its own reader."""
    try:
        read: Any = json.loads(raw, object_pairs_hook=_once)
    except RecursionError:
        raise ValueError("nested too deep") from None
    if not isinstance(read, dict) or read.get("contract") != CONTRACT:
        raise ValueError("not a list of the outside")
    revision, end = read.get("revision"), read.get("not_after")
    if type(revision) is not int or not 0 < revision < 10 ** 9 or type(end) is not int:
        raise ValueError("no revision or no end")
    body = {k: v for k, v in read.items() if k not in ("contract", "revision", "not_after")}
    if body == {"off": True} and body["off"] is True:
        return Listed(revision, end, None)
    if set(body) != set(DOCUMENTS) or not all(isinstance(d, dict) for d in body.values()):
        raise ValueError("not the three documents")
    return Listed(revision, end, body)


def _same(a: Any, b: Any) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def lost(documents: dict, image: dict) -> str:
    """The first entry of the image's own documents that these remove or change, or "". So the image's are always the narrowest, and
    going back to them never opens anything."""
    parts = [("connections", "connections"), ("own_oauth_providers", "providers"), ("own_keys", "names"), ("own_keys", "key_shapes"),
             ("own_keys", "hosts")]
    for name, part in parts:
        now = documents[name].get(part)
        for entry, value in image[name][part].items():
            if not isinstance(now, dict) or entry not in now or not _same(now[entry], value):
                return f"{part} {entry}"
    refused = documents["own_keys"].get("refuse_domains")
    for domain in image["own_keys"]["refuse_domains"]:
        if not isinstance(refused, list) or domain not in refused:
            return f"refuse_domains {domain}"
    return ""


def _answer(client: httpx.Client, url: str, until: float, connections: list) -> bytes:
    """What the address answers, cut short once it is larger than a list may be. Every step of the connection looks at the time, so
    one that opens after ``until`` is given up at once; one opened before is put in ``connections`` for the one who waits."""
    def in_time(step: str, info: dict) -> None:
        if time.monotonic() > until and ".response_closed." not in step:       # closing is let finish, or the client keeps the request
            raise ValueError("the source is too slow")
        if step == "connection.start_tls.complete":
            connections.append(info["return_value"].get_extra_info("socket"))

    with client.stream("GET", url, extensions={"trace": in_time}) as answer:
        if answer.status_code != 200:
            raise ValueError(f"the source answered {answer.status_code}")
        data = b""
        for part in answer.iter_bytes():
            data += part
            if len(data) > MAX_BYTES:
                break
            if time.monotonic() > until:
                raise ValueError("the source is too slow")
    return data


def _shut_down(connections: list) -> None:
    """End what a thread is still reading, without freeing the connection's number."""
    for one in connections:
        try:
            socket.socket.shutdown(one, socket.SHUT_RDWR)
        except OSError:                               # it ended meanwhile
            pass


class SignedList:
    def __init__(self, source: str, key: Ed25519PublicKey, store, readers: Mapping[str, Reader],
                 transport: Optional[httpx.BaseTransport] = None, now: Callable[[], float] = time.time) -> None:
        """Reads what was kept: StoreUnavailable when the store does not answer, since the broker then does not know what it ran."""
        self.source, self.key, self.readers = source.rstrip("/"), key, readers
        self.revision, self.not_after = 0, 0        # what runs; 0: the image's own documents
        self._lowest = 0                            # nothing up to this number is taken again
        self._reading: Optional[threading.Thread] = None
        self._store, self._transport, self._now = store, transport, now
        self._image = of_image()
        self._version = 0
        self._again(store.get(KEPT))

    def stale(self) -> bool:
        """The list that runs has ended and no newer one came."""
        return 0 < self.not_after <= self._now()

    def refresh(self) -> None:
        """Read the source and take a newer list, or keep what runs and say why."""
        try:
            number = self._read("current").strip()
            if not _NUMBER.fullmatch(number):
                raise ValueError("no number in current")
            if int(number) == self.revision and not self.stale():
                return
            self._take(int(number), self._read(f"{int(number)}.json"), self._read(f"{int(number)}.sig"))
        except (OSError, ValueError, httpx.HTTPError) as why:
            self._say(why)

    def _signed(self, raw: bytes, signature: bytes) -> Listed:
        try:
            self.key.verify(base64.b64decode(signature.strip(), validate=True), digest(raw))
        except InvalidSignature:
            raise ValueError("the signature is not right") from None
        return opened(raw)

    def _places(self, listed: Listed) -> list:
        """What puts the documents in place: all fit, or none is taken."""
        documents = self._image if listed.documents is None else listed.documents
        gone = lost(documents, self._image)
        if gone:
            raise ValueError("it takes away the image's own " + gone)
        try:
            return [self.readers[name](documents[name]) for name in DOCUMENTS]
        except (AttributeError, KeyError, TypeError, re.error) as e:       # a shape no reader expected
            raise ValueError(f"does not fit: {type(e).__name__}") from None

    def _take(self, number: int, raw: bytes, signature: bytes) -> None:
        listed, now = self._signed(raw, signature), self._now()
        if listed.revision != number:
            raise ValueError("not the list that current names")
        self._catch_up()
        if number == self.revision and not self.stale():
            return                                    # it is the one that was kept
        if listed.revision <= self._lowest:
            raise ValueError("not newer than the last one kept")
        if not now < listed.not_after <= now + MAX_LIFE:
            raise ValueError("it has ended, or ends more than a day from now")
        places = self._places(listed)
        kept = {"revision": number, "raw": base64.b64encode(raw).decode(), "sig": signature.strip().decode()}
        try:
            self._version = self._store.put(KEPT, kept, cas=self._version).version
        except StoreUnavailable as e:                 # not kept: not run, or a restart would bring back an older one
            raise ValueError(f"not kept: {e.kind}") from None
        self._run(listed, places)

    def _catch_up(self) -> None:
        """Run what is kept when it is not what this one knows: the answer to its last write was lost, or another process wrote."""
        try:
            record = self._store.get(KEPT)
        except StoreUnavailable as e:
            raise ValueError(f"not kept: {e.kind}") from None
        if (record.version if record else 0) != self._version:
            self._again(record)

    def _again(self, record: Optional[Record]) -> None:
        """What was kept runs again, ended or not. When it does not fit, with this image or this key, or is older than what runs (the
        store was put back), what runs goes on (at a start the image's documents), and no list up to its number is taken."""
        self._version = record.version if record else 0
        if record is None:
            return
        kept = record.data
        try:
            listed = self._signed(base64.b64decode(kept["raw"], validate=True), kept["sig"].encode())
            if listed.revision < self.revision:
                raise ValueError("the kept one is older than the one that runs")
            self._run(listed, self._places(listed))
        except (KeyError, AttributeError, TypeError, ValueError) as why:
            number = kept.get("revision")
            self._lowest = max(self._lowest, number if type(number) is int else 0)
            self._say(why)

    def _run(self, listed: Listed, places: list) -> None:
        for place in places:
            place()
        self.revision, self.not_after = listed.revision, listed.not_after
        self._lowest = max(self._lowest, listed.revision)
        log_event("outside_list_taken", fields={"revision": self.revision, "off": listed.documents is None, "stale": self.stale()})

    def _read(self, name: str) -> bytes:
        if not self.source.startswith("https://"):
            with Path(self.source, name).open("rb") as f:
                data = f.read(MAX_BYTES + 1)
        else:
            data = self._fetched(name)
        if len(data) > MAX_BYTES:
            raise ValueError("too large")
        return data

    def _fetched(self, name: str) -> bytes:
        """The file from an https source within MAX_SECONDS, its headers included. A slower answer is ended: its
        connection is shut down here and closed by the thread that reads it, so its number is never another connection's while that
        thread still uses it. Until that thread has ended nothing more is asked of the source."""
        if self._reading and self._reading.is_alive():
            raise ValueError("the source is too slow")
        got: list = []
        connections: list = []
        until = time.monotonic() + MAX_SECONDS

        def read() -> None:
            try:
                with httpx.Client(transport=self._transport, timeout=10, follow_redirects=False, trust_env=False) as client:
                    got.append(_answer(client, f"{self.source}/{name}", until, connections))
            except Exception as why:                  # told to the one who waits, below
                got.append(why)

        self._reading = threading.Thread(target=read, name="outside-list", daemon=True)
        self._reading.start()
        self._reading.join(MAX_SECONDS)
        if not got:
            _shut_down(connections)
            raise ValueError("the source is too slow")
        if isinstance(got[0], Exception):
            raise got[0]
        return got[0]

    def _say(self, why: Exception) -> None:
        reason = str(why)[:120] if type(why) is ValueError else type(why).__name__
        log_event("outside_list_kept", level="warning", fields={"revision": self.revision, "stale": self.stale(), "why": reason})
