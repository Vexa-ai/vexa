"""Transcription client — an OpenAI-compatible multipart POST to the invocation's
``transcriptionServiceUrl``, with its token.

A connection that fails, a 429 and a 5xx are tried again after a pause, or after the time ``Retry-After``
asks for (the worker restarting, still loading its model, busy for a moment). The pauses of one utterance
are ``MAX_PAUSE_S`` together at most: the next one waits behind it. A timeout is not tried again: the worker
is overloaded, and a retry only deepens the backlog. ``None`` when there is no answer,
``""`` when the answer is that nobody spoke.

An endpoint the CUSTOMER chose (``transcriptionServiceOwner: customer``) may only be a public one: the
bot stands inside the deployment's network, and an address of that network typed into Settings must not
be reached from here. The checked address is the one connected to.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any, Awaitable, Callable, Optional

import httpx

#: What the pauses between the tries of one utterance add up to at most, in seconds.
MAX_PAUSE_S = 15.0
PATH = "/v1/audio/transcriptions"
#: (host, port) -> addresses
Resolver = Callable[[str, int], Awaitable[list[str]]]


def endpoint(url: str) -> str:
    """The transcription URL: the configured base, or the full path if it already carries it."""
    url = url.rstrip("/")
    return url if url.endswith(PATH) else url + PATH


async def _resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


#: IPv6 ranges that carry an IPv4 address a gateway sends on: NAT64 (RFC 6052, RFC 8215) and 6to4.
_CARRIES_IPV4 = tuple(ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16"))


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast and not any(ip in net for net in _CARRIES_IPV4)


async def pinned_request(url: str, resolve: Resolver) -> tuple[str, dict[str, str], dict[str, str]]:
    """``url`` with its host replaced by its checked address, and the headers and request extensions
    that keep the name for HTTP and TLS. ``ValueError`` when any of its addresses is not public."""
    parsed = httpx.URL(url)
    addresses = await resolve(parsed.host, parsed.port or (443 if parsed.scheme == "https" else 80))
    if not addresses or not all(_is_public(a) for a in addresses):
        raise ValueError("the customer's transcription endpoint does not resolve to a public address")
    return (str(parsed.copy_with(host=addresses[0])), {"host": parsed.netloc.decode()},
            {"sni_hostname": parsed.host})


def _asked_pause(res: httpx.Response) -> Optional[float]:
    """The seconds ``Retry-After`` asks for; ``None`` without one, or with a date."""
    try:
        asked = float(res.headers.get("retry-after", ""))
    except ValueError:
        return None
    return asked if asked >= 0 else None


async def transcribe(
    wav: bytes,
    *,
    url: str,
    client: httpx.AsyncClient,
    token: Optional[str] = None,
    language: Optional[str] = None,
    model: Optional[str] = None,
    public_only: bool = False,
    resolve: Resolver = _resolve,
    timeout: float = 600.0,
    attempts: int = 3,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    log: Callable[[str], None] = lambda m: print(m, flush=True),
) -> Optional[str]:
    data = {"model": model or "whisper-1", **({"language": language} if language else {})}
    url = endpoint(url)
    paused = 0.0
    for attempt in range(1, attempts + 1):
        headers = {"authorization": f"Bearer {token}"} if token else {}
        target, extensions = url, {}
        try:
            if public_only:
                target, host, extensions = await pinned_request(url, resolve)
                headers.update(host)
            res: Any = await client.post(
                target, data=data, files={"file": ("utterance.wav", wav, "audio/wav")},
                headers=headers, extensions=extensions, timeout=timeout)
            if res.status_code == 200:
                return (res.json().get("text") or "").strip()
            fault, asked = f"HTTP {res.status_code}", _asked_pause(res)
            again = res.status_code == 429 or res.status_code >= 500
        except httpx.ConnectError as e:
            fault, asked, again = f"worker unreachable: {e}", None, True
        except Exception as e:  # noqa: BLE001 — one lost utterance, never a lost bot
            log(f"[discord-bot] transcribe error: {type(e).__name__}: {e}")
            return None
        pause = 2.0 * attempt if asked is None else asked
        if not again or attempt == attempts or not paused + pause <= MAX_PAUSE_S:
            log(f"[discord-bot] transcribe {fault}, given up after {attempt} tries")
            return None
        paused += pause
        await sleep(pause)
    return None
