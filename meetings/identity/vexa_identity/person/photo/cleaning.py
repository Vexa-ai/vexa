"""Every stored image is decoded and written again from its pixels alone, so no metadata survives.

EXIF (GPS included), XMP, ICC profiles, PNG text chunks and comments are gone: a phone photo never
tells colleagues where it was taken. The type is decided by the bytes' structure, never by a name or
a claimed type.
"""
from __future__ import annotations

import base64
import binascii
import io
import struct
from typing import Tuple

#: The largest photo identity keeps, in bytes (and takes in).
MAX_BYTES = 200 * 1024
#: The largest side a photo may declare, in pixels; a stored photo is at most STORED_SIDE.
MAX_SIDE = 4096
STORED_SIDE = 1024
PNG, JPEG, WEBP = "image/png", "image/jpeg", "image/webp"
CONTENT_TYPES = frozenset({PNG, JPEG, WEBP})


class Refused(ValueError):
    """An image identity will not keep. The message is safe to show the person."""


def clean(body: bytes) -> Tuple[bytes, str]:
    """The image re-encoded from its pixels alone, and its type — or :class:`Refused`.

    Checked by structure first (``sniff``: type, size, declared sides), then decoded by Pillow and
    written again with NOTHING but the pixels: no EXIF (so no GPS), no XMP, no ICC profile, no PNG
    text chunk, no comment. The orientation EXIF carried is applied to the pixels first, so the
    face is upright. An animated image keeps its first frame. A result over ``MAX_BYTES`` is made
    smaller; one that still does not fit is refused."""
    ctype = sniff(body)
    try:
        from PIL import Image, ImageOps  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover — the image always carries Pillow
        raise Refused("this server cannot read images") from e
    Image.MAX_IMAGE_PIXELS = MAX_SIDE * MAX_SIDE
    try:
        with Image.open(io.BytesIO(body)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(body)) as im:
            im.seek(0)
            im.load()
            img = ImageOps.exif_transpose(im) or im
            img = img.copy()
    except Refused:
        raise
    except Exception:  # noqa: BLE001 — anything Pillow cannot decode is not a photo
        raise Refused("that image could not be read") from None
    want_alpha = ctype != JPEG and (img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info)
    img = img.convert("RGBA" if want_alpha else "RGB")
    img.info = {}
    if max(img.size) > STORED_SIDE:
        img.thumbnail((STORED_SIDE, STORED_SIDE))

    def encode(im) -> bytes:
        out = io.BytesIO()
        if ctype == JPEG:
            im.save(out, format="JPEG", quality=88, optimize=True)
        elif ctype == PNG:
            im.save(out, format="PNG", optimize=True)
        else:
            im.save(out, format="WEBP", quality=88, method=4)
        return out.getvalue()

    data = encode(img)
    side = max(img.size)
    while len(data) > MAX_BYTES and side > 64:
        side = int(side * 0.7)
        smaller = img.copy()
        smaller.thumbnail((side, side))
        data = encode(smaller)
    if len(data) > MAX_BYTES:
        raise Refused(f"a photo is at most {MAX_BYTES // 1024} KB")
    return data, ctype


def sniff(body: bytes) -> str:
    """The image's real type (``image/png|jpeg|webp``), or :class:`Refused`. Decided by the bytes'
    structure, never by a name or a claimed type."""
    if not isinstance(body, (bytes, bytearray)) or not body:
        raise Refused("there is no image")
    body = bytes(body)
    if len(body) > MAX_BYTES:
        raise Refused(f"a photo is at most {MAX_BYTES // 1024} KB")
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        ctype, (w, h) = PNG, _png_dims(body)
    elif body.startswith(b"\xff\xd8\xff"):
        ctype, (w, h) = JPEG, _jpeg_dims(body)
    elif body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        ctype, (w, h) = WEBP, _webp_dims(body)
    else:
        raise Refused("a photo is a PNG, JPEG or WebP image")
    if not (0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE):
        raise Refused(f"a photo is at most {MAX_SIDE} pixels on a side")
    return ctype


def decode_data(text: str) -> bytes:
    """Base64 (optionally a ``data:image/…;base64,`` URL) → bytes, or :class:`Refused`."""
    raw = (text or "").strip()
    if raw.startswith("data:"):
        head, _, raw = raw.partition(",")
        if ";base64" not in head:
            raise Refused("an image is sent as base64")
    raw = "".join(raw.split())
    if len(raw) > (MAX_BYTES * 4) // 3 + 8:
        raise Refused(f"a photo is at most {MAX_BYTES // 1024} KB")
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise Refused("an image is sent as base64") from None


def _png_dims(b: bytes) -> Tuple[int, int]:
    if len(b) < 33 or b[12:16] != b"IHDR" or struct.unpack(">I", b[8:12])[0] != 13:
        raise Refused("that PNG has no header")
    if b"IEND" not in b[-16:]:
        raise Refused("that PNG is cut short")
    return struct.unpack(">II", b[16:24])

_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg_dims(b: bytes) -> Tuple[int, int]:
    if b"\xff\xd9" not in b[-1024:]:
        raise Refused("that JPEG is cut short")
    i = 2
    while i + 4 <= len(b):
        if b[i] != 0xFF:
            raise Refused("that JPEG is not well formed")
        marker = b[i + 1]
        if marker == 0xFF:            # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = struct.unpack(">H", b[i + 2:i + 4])[0]
        if seg < 2:
            raise Refused("that JPEG is not well formed")
        if marker in _SOF:
            if i + 9 > len(b):
                break
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        if marker == 0xDA:            # start of scan with no frame header before it
            break
        i += 2 + seg
    raise Refused("that JPEG has no frame header")


def _webp_dims(b: bytes) -> Tuple[int, int]:
    if len(b) < 30:
        raise Refused("that WebP is cut short")
    riff = struct.unpack("<I", b[4:8])[0]
    if riff + 8 > len(b) or riff < 22:
        raise Refused("that WebP is cut short")
    chunk = b[12:16]
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(b[24:27], "little")
        h = 1 + int.from_bytes(b[27:30], "little")
        return w, h
    if chunk == b"VP8 ":
        if b[23:26] != b"\x9d\x01\x2a":
            raise Refused("that WebP is not well formed")
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L":
        if b[20] != 0x2F:
            raise Refused("that WebP is not well formed")
        bits = int.from_bytes(b[21:25], "little")
        return 1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF)
    raise Refused("that WebP is not well formed")
