"""How a request goes out to a Brain: one request, its whole answer, and an end to the wait for it."""
import json
import socket
import time
import urllib.parse
import urllib.request
import zlib
from http.client import HTTPException
from typing import NamedTuple

from installer import Refused

ANSWER_BYTES = 128 << 20                                    # of one answer, unzipped too: a Brain that is not one cannot fill the memory
A_FORM = "application/x-www-form-urlencoded"
ON_THIS_MACHINE = ("127.0.0.1", "localhost", "::1")         # as in core/api/signin/host.py#ON_THIS_COMPUTER
PORTS = {"https": 443, "http": 80}


class Reply(NamedTuple):
    status: int
    headers: dict                                           # their names in small letters
    body: dict                                              # {} when what came was not one of ours


class Brain:
    """The real one. `address`: https://brain.example, or http on this machine. inside: this runs beside the API, in its own network, where nothing has https"""

    def __init__(self, address, inside=False):
        self.address = origin_of(address, inside)
        self.opener = STRAIGHT if inside or on_this_machine(self.address) else THROUGH_A_PROXY

    def ask(self, method, path, body=None, key=None, headers=None, seconds=30):
        """Whatever the status. `seconds` are for the whole answer. `not_sent`: it never left this machine. `no_answer`: it may have been done"""
        headers = {"User-Agent": "installer/1", "Accept": "application/json", "Accept-Encoding": "gzip", "Content-Type": "application/json", **(headers or {})}
        if key is not None: headers["Authorization"] = "Bearer " + key
        sent = None if body is None else urllib.parse.urlencode(body).encode() if headers["Content-Type"] == A_FORM else json.dumps(body).encode()
        request = urllib.request.Request(self.address + path, data=sent, method=method, headers=headers)
        until = time.monotonic() + seconds
        try:
            with self.opener.open(request, timeout=seconds) as response:
                status, said = response.status, {name.lower(): value for name, value in response.headers.items()}
                came = unzipped(said, whole(response, until))
        except (OSError, HTTPException) as wrong:
            if never_left(wrong): raise Refused("not_sent", "%s cannot be reached" % self.address) from None
            raise no_answer(type(wrong).__name__) from None  # its own text may hold what the server sent
        if 300 <= status < 400:
            raise Refused("not_sent", "%s sends on to %s. A key goes to no address but the one it is for: give that one" % (self.address, said.get("location", "nowhere")))
        try: read = json.loads(came or b"{}")
        except ValueError:
            if status < 400: raise no_answer("what came is not JSON") from None
            read = {}                                       # a front of the Brain answers in words of its own
        return Reply(status, said, read if isinstance(read, dict) else {})


def no_answer(why): return Refused("no_answer", "the Brain gave no whole answer (%s)" % why)


# ---- No request goes on to where an answer sends it, for it carries a key

class AsItIs(urllib.request.HTTPErrorProcessor):
    def http_response(self, request, response): return response
    https_response = http_response


THROUGH_A_PROXY = urllib.request.build_opener(AsItIs)
STRAIGHT = urllib.request.build_opener(AsItIs, urllib.request.ProxyHandler({}))      # a proxy would get what goes to this machine or stays inside, and unencrypted


def never_left(wrong): return isinstance(getattr(wrong, "reason", wrong), (ConnectionRefusedError, socket.gaierror))


# ---- The answer, whole or not at all

def whole(response, until):
    """an answer that trickles in ends too: the time is for all of it, not for one piece"""
    held, size = [], 0
    while more := response.read1(1 << 16):
        held.append(more)
        size += len(more)
        if size > ANSWER_BYTES: raise no_answer("it is longer than %d bytes" % ANSWER_BYTES)
        if time.monotonic() > until: raise no_answer("not in time")
    return b"".join(held)


def unzipped(headers, came):
    if headers.get("content-encoding", "").strip().lower() != "gzip" or not came: return came
    unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try: out = unzip.decompress(came, ANSWER_BYTES)
    except zlib.error: raise no_answer("it cannot be unzipped") from None
    if unzip.unconsumed_tail or not unzip.eof or unzip.unused_data: raise no_answer("it is cut, or too long unzipped")
    return out


# ---- Addresses

def on_this_machine(address): return urllib.parse.urlsplit(address).hostname in ON_THIS_MACHINE


def origin_of(address, inside=False):
    parts = urllib.parse.urlsplit(address.rstrip("/"))
    if parts.scheme not in PORTS or not parts.hostname or parts.path or parts.query: raise Refused("not_sent", "the address of a Brain is like https://brain.example")
    if "@" in parts.netloc: raise Refused("not_sent", "the address of a Brain holds no name and no password")
    if parts.scheme == "http" and not inside and not on_this_machine(address): raise Refused("not_sent", "https, or http on this machine: else a key could be read on the way")
    return "%s://%s" % (parts.scheme, parts.netloc)


def same_origin(address, origin):
    try: one, other = (urllib.parse.urlsplit(each) for each in (address, origin))
    except (ValueError, TypeError, AttributeError): return False
    return (one.scheme, one.hostname, one.port or PORTS.get(one.scheme)) == (other.scheme, other.hostname, other.port or PORTS.get(other.scheme))
