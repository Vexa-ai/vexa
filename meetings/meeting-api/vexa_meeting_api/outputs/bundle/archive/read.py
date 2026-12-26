"""An archive read and checked end to end, before a byte of it reaches a store.

Refused, each with its contract code: not a zip or no manifest (``not_a_bundle``), a major version this
code does not know (``unsupported_version``), a name that could leave the folder (``unsafe_path``), a link,
an encrypted or repeated entry (``unsafe_entry``), too many entries or bytes (``too_large``), an archive
that disagrees with its manifest (``manifest_mismatch``, ``hash_mismatch``), a part that does not fit the
schema (``invalid_part``) and a recording that is not what its name says (``unsafe_media``).
"""
from __future__ import annotations

import json
import zipfile
from typing import BinaryIO, Callable, Optional, Union

from vexa_meeting_api.outputs.bundle.archive.conform import conform
from vexa_meeting_api.outputs.bundle.archive.entries import cap_for, inflate, open_checked, read_bounded, source_size
from vexa_meeting_api.outputs.bundle.archive.limits import (
    MAX_BUNDLE_BYTES,
    MAX_JSON_PART_BYTES,
    MAX_NOTES_PAGE_BYTES,
    MAX_PARTS_BYTES,
    MAX_WORKSPACE_FILE_BYTES,
)
from vexa_meeting_api.outputs.bundle.archive.parts import CONTRACT, FORMAT_MAJOR, ROLE_FOR, MediaBlob, ParsedBundle
from vexa_meeting_api.outputs.bundle.archive.refusal import BundleRefused
from vexa_meeting_api.outputs.bundle.archive.text import check_notes


def read_bundle(raw: "Union[bytes, BinaryIO]") -> ParsedBundle:
    """Validate an archive (bytes, or a seekable file such as ``spool`` returns) end to end and
    return its parts, or raise :class:`BundleRefused`. Media is verified as a stream and not held:
    each ``MediaBlob.load()`` reads it again from ``raw``, so ``raw`` stays open while it is stored."""
    size = source_size(raw)
    if size > MAX_BUNDLE_BYTES:
        raise BundleRefused("too_large", f"the bundle is {size} bytes (max {MAX_BUNDLE_BYTES})")
    zf, infos = open_checked(raw)
    seen = {i.filename for i in infos}
    if "manifest.json" not in seen:
        raise BundleRefused("not_a_bundle", "the archive has no manifest.json")

    by_name = {i.filename: i for i in infos}
    manifest = _load_json("manifest.json", inflate(zf, by_name["manifest.json"], MAX_JSON_PART_BYTES))
    if not isinstance(manifest, dict) or manifest.get("contract") != CONTRACT:
        raise BundleRefused("unsupported_version",
                            f"manifest.json does not declare contract {CONTRACT!r} "
                            f"(got {manifest.get('contract') if isinstance(manifest, dict) else None!r})")
    version = str(manifest.get("format_version") or "")
    major = version.split(".", 1)[0]
    if not major.isdigit() or int(major) != FORMAT_MAJOR:
        raise BundleRefused("unsupported_version",
                            f"format_version {version!r} — this deployment reads {FORMAT_MAJOR}.x only")
    reason = conform("Manifest", manifest)
    if reason:
        raise BundleRefused("invalid_part", f"manifest.json: {reason}")

    listed = {}
    for f in manifest["files"]:
        if f["path"] in listed:
            raise BundleRefused("manifest_mismatch", f"{f['path']!r} is listed twice")
        listed[f["path"]] = f
    present = seen - {"manifest.json"}
    unlisted = sorted(present - set(listed))
    if unlisted:
        raise BundleRefused("manifest_mismatch", f"entries the manifest does not list: {unlisted[:5]}")
    missing = sorted(set(listed) - present)
    if missing:
        raise BundleRefused("manifest_mismatch", f"files the manifest lists but the archive lacks: {missing[:5]}")
    for path, f in listed.items():
        expected = dict(ROLE_FOR).get(path) or path.split("/", 1)[0]
        if f["role"] != expected:
            raise BundleRefused("manifest_mismatch", f"{path!r} is listed as role {f['role']!r}, not {expected!r}")
    for required in ("meeting.json", "transcript.json"):
        if required not in listed:
            raise BundleRefused("manifest_mismatch", f"a bundle must carry {required}")

    blobs: dict = {}
    heads: dict = {}
    for path, f in listed.items():
        data, length, digest, head = read_bounded(zf, by_name[path], cap_for(path),
                                                   keep=not path.startswith("media/"))
        if length != f["bytes"] or digest != f["sha256"]:
            raise BundleRefused("hash_mismatch", f"{path!r} does not match its manifest length/SHA-256")
        blobs[path] = data
        heads[path] = head

    meeting = _load_json("meeting.json", blobs["meeting.json"])
    transcript = _load_json("transcript.json", blobs["transcript.json"])
    annotations = (_load_json("annotations.json", blobs["annotations.json"])
                   if "annotations.json" in blobs else {"metadata": {}, "notes": None})
    for shape, name, doc in (("Meeting", "meeting.json", meeting),
                             ("Transcript", "transcript.json", transcript),
                             ("Annotations", "annotations.json", annotations)):
        reason = conform(shape, doc)
        if reason:
            raise BundleRefused("invalid_part", f"{name}: {reason}")
    if len(json.dumps(annotations["metadata"], separators=(",", ":"), ensure_ascii=False).encode("utf-8")) > 16 * 1024:
        raise BundleRefused("invalid_part", "annotations.json: metadata exceeds 16 KiB")

    media = []
    declared_media = {m["path"]: m for m in meeting["media"]}
    for path in sorted(p for p in listed if p.startswith("media/")):
        part = declared_media.get(path)
        if part is None:
            raise BundleRefused("manifest_mismatch", f"{path!r} is not declared in meeting.json media")
        if not path.endswith("." + part["format"]):
            raise BundleRefused("unsafe_media", f"{path!r} does not carry its declared format {part['format']!r}")
        if not _media_magic_ok(part["format"], heads[path]):
            raise BundleRefused("unsafe_media", f"{path!r} is not a {part['format']} container")
        media.append(MediaBlob(path=path, type=part["type"], format=part["format"],
                               duration_seconds=part.get("duration_seconds"), size=listed[path]["bytes"],
                               loader=_media_loader(zf, by_name[path], listed[path])))
    undelivered = sorted(set(declared_media) - set(listed))
    if undelivered:
        raise BundleRefused("manifest_mismatch", f"meeting.json declares media the bundle lacks: {undelivered}")

    workspace = sorted((p, blobs[p]) for p in listed if p.startswith("workspace/"))
    notes_page = check_notes(blobs["notes.md"]) if "notes.md" in blobs else None
    return ParsedBundle(manifest=manifest, meeting=meeting, transcript=transcript,
                        annotations=annotations, media=media, workspace=workspace,
                        notes_page=notes_page)


def read_parts(raw: "Union[bytes, BinaryIO]") -> "tuple[list, Optional[bytes]]":
    """``(workspace [(path, bytes)], notes_page bytes | None)`` from a parts archive (bytes, or a
    seekable file such as ``spool`` returns), under the same entry rules and caps as a bundle, or
    :class:`BundleRefused`."""
    size = source_size(raw)
    if size > MAX_PARTS_BYTES:
        raise BundleRefused("too_large", f"the parts archive is {size} bytes (max {MAX_PARTS_BYTES})")
    zf, infos = open_checked(raw)
    workspace, notes = [], None
    for info in infos:
        name = info.filename
        if name == "notes.md":
            notes = inflate(zf, info, MAX_NOTES_PAGE_BYTES)
            check_notes(notes)
        elif name.startswith("workspace/"):
            workspace.append((name, inflate(zf, info, MAX_WORKSPACE_FILE_BYTES)))
        else:
            raise BundleRefused("manifest_mismatch", f"{name!r} is not a part an export takes")
    return sorted(workspace), notes


def _media_loader(zf: zipfile.ZipFile, info: zipfile.ZipInfo, listed: dict) -> Callable[[], bytes]:
    def load() -> bytes:
        data, length, digest, _head = read_bounded(zf, info, cap_for(info.filename))
        if length != listed["bytes"] or digest != listed["sha256"]:
            raise BundleRefused("hash_mismatch", f"{info.filename!r} changed after it was verified")
        return data
    return load


def _media_magic_ok(fmt: str, data: bytes) -> bool:
    if fmt in ("webm", "mkv"):
        return data[:4] == b"\x1a\x45\xdf\xa3"
    if fmt == "mp4":
        return data[4:8] == b"ftyp"
    if fmt == "wav":
        return data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    return False


def _load_json(name: str, data: bytes):
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise BundleRefused("invalid_part", f"{name} is not UTF-8 JSON: {e}")
