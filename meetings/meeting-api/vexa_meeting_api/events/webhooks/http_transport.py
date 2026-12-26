"""The production side of the injected transport: httpx, one client per POST."""
from __future__ import annotations

import asyncio

import httpx

from vexa_meeting_api.events.webhooks.ports import Transport
from vexa_shared.outbound_url import build_pinned_transport

CUSTOMER_TIMEOUT_S = 10.0
# The whole send to a customer, every address tried and the answer read: well under the retry lease
# (retry_worker.DEFAULT_LEASE_SECONDS), so a send is never taken for orphaned while it still runs.
CUSTOMER_DEADLINE_S = 30.0
# Only the status of an answer is used. A usual answer is read to its end, so the receiver can finish writing it;
# of a longer one the rest is left unread.
CUSTOMER_ANSWER_BYTES = 64 * 1024


async def pinned_transport(url: str, body: bytes, headers: dict) -> httpx.Response:
    """POST to a customer's endpoint.

    The host is resolved and checked again at connect and the socket dials the checked address,
    so a DNS record flipped after the URL was accepted cannot reach an internal host. A host with
    several addresses is dialled at each in turn, and the whole send ends after CUSTOMER_DEADLINE_S.
    The answer comes back with its status alone.
    """
    async def send() -> httpx.Response:
        async with client.stream("POST", url, content=body, headers=headers) as answer:
            async for _ in answer.aiter_raw():
                if answer.num_bytes_downloaded > CUSTOMER_ANSWER_BYTES:
                    break
            return answer

    async with httpx.AsyncClient(timeout=CUSTOMER_TIMEOUT_S, transport=build_pinned_transport()) as client:
        return await asyncio.wait_for(send(), CUSTOMER_DEADLINE_S)


def plain_transport(timeout: float) -> Transport:
    """POST to an operator's target: the operator chose the destination at boot, so it is not pinned."""
    async def transport(url: str, body: bytes, headers: dict) -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(url, content=body, headers=headers)

    return transport
