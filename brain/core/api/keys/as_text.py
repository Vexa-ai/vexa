"""Bytes as a text that an address and a header take: base64 in the letters of an address, without the signs that only fill its end."""

import base64


def text_of(content: bytes) -> str: return base64.urlsafe_b64encode(content).rstrip(b"=").decode()


def bytes_of(text: str) -> bytes:
    """Raises ValueError when it is no such text."""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
