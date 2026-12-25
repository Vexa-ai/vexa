"""A picture is fetched at the address the outbound guard checked."""
import asyncio

import httpx

from vexa_identity.person.photo import photos


def test_the_picture_is_fetched_at_the_address_the_guard_checked():
    seen, body = [], b"\xff\xd8\xff picture"

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=body)

    got = asyncio.run(photos.fetch_image("  https://93.184.216.34/p.jpg \n", transport=httpx.MockTransport(handler)))
    assert got == body
    assert seen == ["https://93.184.216.34/p.jpg"]
