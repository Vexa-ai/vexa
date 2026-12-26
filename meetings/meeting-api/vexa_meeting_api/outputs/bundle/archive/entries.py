"""An archive opened safely: every entry's name, kind and size is checked before it is used."""
from __future__ import annotations

import io
import re
import stat
import zipfile
import zlib
from hashlib import sha256
from typing import BinaryIO, Optional, Union

from vexa_meeting_api.outputs.bundle.archive.limits import (
    MAX_ENTRIES,
    MAX_INFLATION_RATIO,
    MAX_JSON_PART_BYTES,
    MAX_NOTES_PAGE_BYTES,
    MAX_TOTAL_UNCOMPRESSED,
    MAX_WORKSPACE_FILE_BYTES,
    RATIO_FLOOR,
)
from vexa_meeting_api.outputs.bundle.archive.parts import ENTRY_PATH
from vexa_meeting_api.outputs.bundle.archive.refusal import BundleRefused


def open_checked(raw: "Union[bytes, BinaryIO]") -> "tuple[zipfile.ZipFile, list]":
    """The archive and its entries, every entry having passed the header rules and the caps."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw) if isinstance(raw, (bytes, bytearray, memoryview)) else raw)
        infos = zf.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError) as e:
        raise BundleRefused("not_a_bundle", f"not a zip archive: {e}")
    if len(infos) > MAX_ENTRIES:
        raise BundleRefused("too_large", f"{len(infos)} entries (max {MAX_ENTRIES})")

    seen: set = set()
    total = 0
    for info in infos:
        problem = _entry_problem(info)
        if problem:
            raise BundleRefused(*problem)
        if info.filename in seen:
            raise BundleRefused("unsafe_entry", f"{info.filename!r} appears twice")
        seen.add(info.filename)
        cap = cap_for(info.filename)
        if info.file_size > cap:
            raise BundleRefused("too_large", f"{info.filename!r} declares {info.file_size} bytes (max {cap})")
        total += info.file_size
        if (info.compress_type == zipfile.ZIP_DEFLATED and info.file_size > RATIO_FLOOR
                and info.file_size > MAX_INFLATION_RATIO * max(info.compress_size, 1)):
            raise BundleRefused("too_large", f"{info.filename!r} inflates more than {MAX_INFLATION_RATIO}:1")
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise BundleRefused("too_large", f"the bundle inflates to {total} bytes (max {MAX_TOTAL_UNCOMPRESSED})")
    return zf, infos


def _entry_problem(info: zipfile.ZipInfo) -> Optional[tuple]:
    """(code, detail) for an entry that is unsafe by its header alone, else None."""
    name = info.filename
    if name.endswith("/"):
        return "unsafe_entry", f"{name!r}: directory entries are not part of a bundle"
    if (name.startswith("/") or "\\" in name or re.match(r"^[A-Za-z]:", name)
            or any(seg in ("", ".", "..") for seg in name.split("/"))):
        return "unsafe_path", f"{name!r}: a bundle path is relative, forward-slash, with no '.' or '..'"
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
        kind = "a symlink" if stat.S_ISLNK(mode) else "not a regular file"
        return "unsafe_entry", f"{name!r} is {kind}"
    if info.flag_bits & 0x1:
        return "unsafe_entry", f"{name!r} is encrypted"
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        return "unsafe_entry", f"{name!r}: compression method {info.compress_type} (stored or deflate only)"
    if name != "manifest.json" and not ENTRY_PATH.match(name):
        return "unsafe_path", f"{name!r} is not a path a meeting bundle may hold"
    return None


def cap_for(name: str) -> int:
    if name == "notes.md":
        return MAX_NOTES_PAGE_BYTES
    if name.endswith(".json") and "/" not in name:
        return MAX_JSON_PART_BYTES
    if name.startswith("workspace/"):
        return MAX_WORKSPACE_FILE_BYTES
    return MAX_TOTAL_UNCOMPRESSED


def read_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int, *, keep: bool = True) -> "tuple":
    """Inflate one entry, never past ``cap`` — the declared size was already checked, and this
    holds even when the header lies about it. Answers ``(bytes | None, length, sha256 hex, head)``:
    with ``keep=False`` the entry is hashed as a stream and only its first 16 bytes are held."""
    out = bytearray()
    digest = sha256()
    length = 0
    head = b""
    try:
        with zf.open(info) as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                length += len(chunk)
                if length > cap:
                    raise BundleRefused("too_large", f"{info.filename!r} inflates past its {cap}-byte cap")
                digest.update(chunk)
                if len(head) < 16:
                    head = (head + chunk)[:16]
                if keep:
                    out += chunk
    except BundleRefused:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as e:
        raise BundleRefused("not_a_bundle", f"{info.filename!r} cannot be read: {e}")
    return (bytes(out) if keep else None), length, digest.hexdigest(), head


def inflate(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    return read_bounded(zf, info, cap)[0]


def source_size(source: "Union[bytes, BinaryIO]") -> int:
    if isinstance(source, (bytes, bytearray, memoryview)):
        return len(source)
    here = source.tell()
    end = source.seek(0, io.SEEK_END)
    source.seek(here)
    return end
