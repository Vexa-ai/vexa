"""meeting-bundle.v1 — write and read the portable meeting file. PURE: bytes (or a spooled file)
in, bytes or a parsed bundle out; no store, no storage, no HTTP. Standard library plus ``jsonschema``.

THE CANONICAL COPY lives in the contract, ``meetings/shared/contracts/meeting-bundle.v1/bundle_codec.py``,
beside its schema. It is vendored VERBATIM, with the schema beside it, into each service that reads
or writes a bundle — meeting-api (the meeting, transcript, annotations and media) and agent-api
(the workspace and notes-page parts) — because those two may not import each other (P2).
``gate:fact-parity`` holds the copies byte-identical (shared/checks/parity.json).

``write_bundle`` / ``read_bundle`` are the bundle; ``write_parts`` / ``read_parts`` are the PARTS
archive, the workspace tree and the meeting's notes page that agent-api hands meeting-api (through
the person's client) to place inside an export. The conformance tests hold both directions to the
goldens the Node validator re-derives.

What ``read_bundle`` refuses, before a single byte reaches a store (each a :class:`BundleRefused`
carrying one contract ``Refusal`` code):

* an archive that is not a zip, or has no ``manifest.json`` (``not_a_bundle``);
* a ``contract``/``format_version`` major this code does not know (``unsupported_version``);
* an entry name that is absolute, has a backslash, a drive letter, a ``.``/``..`` segment, or does
  not match the contract's path grammar (``unsafe_path``) — the zip-slip class, refused by NAME so
  nothing is ever joined onto a filesystem path;
* a symlink, a device or other special entry, an encrypted entry, a compression method other than
  stored/deflate, a duplicate name (``unsafe_entry``);
* more entries, more bytes, or a higher inflation ratio than the caps below (``too_large``) — the
  declared sizes are checked first and the actual inflation is bounded too, so a lying header does
  not get past;
* an entry the manifest does not list, a listed file the archive lacks, or a role that disagrees
  with its path (``manifest_mismatch``);
* a length or SHA-256 that differs from the manifest (``hash_mismatch``);
* a part that does not conform to the schema (``invalid_part``);
* a media part whose bytes are not the container its extension names (``unsafe_media``).

THE INTAKE both importers share is here too, so an upload is bounded the same way on each side:
``spool`` lands the request body in a temporary file (memory only up to ``SPOOL_IN_MEMORY_BYTES``,
then disk) and refuses it the moment it passes its cap (``too_large``); ``IntakeSlots`` admits at
most ``MAX_CONCURRENT_INTAKES`` archives per process and refuses the next one (``busy``) instead of
queueing it. ``read_bundle`` hash-checks each media entry as a stream and keeps none of it: a
``MediaBlob`` read from an archive loads its bytes only when the importer stores it, one at a time.
"""
from __future__ import annotations

import io
import json
import re
import stat
import tempfile
import threading
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import AsyncIterator, BinaryIO, Callable, Optional, Union

CONTRACT = "meeting-bundle.v1"
#: 1.1 adds the optional `meeting.context` and removes join/invite tokens from text parts.
FORMAT_VERSION = "1.1"
FORMAT_MAJOR = 1

# ── Caps. Refused, never truncated: a partial import is a meeting with holes nobody can see. ────────
MAX_BUNDLE_BYTES = 512 * 1024 * 1024          # the archive as uploaded
MAX_ENTRIES = 2001                             # manifest + 2000 listed files
MAX_TOTAL_UNCOMPRESSED = 1024 * 1024 * 1024    # every entry, inflated
MAX_JSON_PART_BYTES = 32 * 1024 * 1024         # meeting / transcript / annotations / manifest
MAX_WORKSPACE_FILE_BYTES = 16 * 1024 * 1024
MAX_NOTES_PAGE_BYTES = 1024 * 1024             # notes.md, the meeting's page (UTF-8 markdown)
MAX_PARTS_BYTES = 256 * 1024 * 1024            # the parts archive as handed to an export
MAX_INFLATION_RATIO = 200                      # deflated entries over 1 MiB
MAX_CONCURRENT_INTAKES = 2                     # archives one process reads at once
SPOOL_IN_MEMORY_BYTES = 1024 * 1024            # an upload past this lands on disk
_RATIO_FLOOR = 1024 * 1024

MEDIA_CONTENT_TYPES = {
    ("audio", "webm"): "audio/webm",
    ("video", "webm"): "video/webm",
    ("audio", "wav"): "audio/wav",
    ("video", "wav"): "audio/wav",
    ("audio", "mkv"): "audio/x-matroska",
    ("video", "mkv"): "video/x-matroska",
    ("audio", "mp4"): "audio/mp4",
    ("video", "mp4"): "video/mp4",
}

# The path grammar is the schema's EntryPath, compiled once and applied to every entry NAME.
_ENTRY_PATH = re.compile(
    r"^(meeting\.json|transcript\.json|annotations\.json|notes\.md"
    r"|media/[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(webm|wav|mkv|mp4)"
    r"|workspace/([A-Za-z0-9_][A-Za-z0-9._ -]{0,127}/){0,15}[A-Za-z0-9_][A-Za-z0-9._ -]{0,127})$"
)
def is_bundle_path(path: str) -> bool:
    """True when ``path`` is a name a bundle may hold (the schema's EntryPath)."""
    return bool(_ENTRY_PATH.match(path))


_ROLE_FOR = (("meeting.json", "meeting"), ("transcript.json", "transcript"),
             ("annotations.json", "annotations"), ("notes.md", "notes"))
KNOWN_ROLES = frozenset({"meeting", "transcript", "annotations", "notes", "media", "workspace"})
# A deterministic archive: every entry carries the same stamp, so the same input is the same bytes.
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
# Text is stored as text and rendered as text; what is removed is what no transcript needs and
# what a renderer or a terminal could act on: C0 controls other than tab/newline, DEL and the C1 set.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class BundleRefused(Exception):
    """One refusal, one contract code, one sentence the caller reads."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail

    def body(self) -> dict:
        return {"code": self.code, "detail": self.detail}


@dataclass
class MediaBlob:
    """One recording. Written: ``data`` holds its bytes. Read from an archive: ``data`` is None,
    ``size`` is its verified length, and ``load()`` inflates it — again hash-checked — only when the
    importer stores it."""
    path: str
    type: str
    format: str
    duration_seconds: Optional[float]
    data: Optional[bytes] = None
    size: int = 0
    loader: Optional[Callable[[], bytes]] = field(default=None, repr=False, compare=False)

    @property
    def content_type(self) -> str:
        return MEDIA_CONTENT_TYPES[(self.type, self.format)]

    @property
    def length(self) -> int:
        return len(self.data) if self.data is not None else self.size

    def load(self) -> bytes:
        if self.data is not None:
            return self.data
        if self.loader is None:
            raise ValueError(f"{self.path!r} carries neither bytes nor a loader")
        return self.loader()


@dataclass
class ParsedBundle:
    manifest: dict
    meeting: dict
    transcript: dict
    annotations: dict
    media: list = field(default_factory=list)          # [MediaBlob]
    workspace: list = field(default_factory=list)      # [(path, bytes)]
    notes_page: Optional[str] = None                   # notes.md, the meeting's page

    @property
    def bundle_id(self) -> str:
        return self.manifest["bundle_id"]


# ── schema ──────────────────────────────────────────────────────────────────────────────────────
_SCHEMA_FILE = "meeting-bundle.schema.json"


@lru_cache(maxsize=1)
def _schema() -> dict:
    """The sealed schema: the byte-identical copy beside this file (vendored with it)."""
    return json.loads(Path(__file__).with_name(_SCHEMA_FILE).read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _validator(shape: str):
    from jsonschema import Draft202012Validator, FormatChecker

    schema = _schema()
    return Draft202012Validator({"$ref": f"#/$defs/{shape}", "$defs": schema["$defs"]},
                                format_checker=FormatChecker())


def conform(shape: str, doc) -> Optional[str]:
    """The first schema violation of ``doc`` as ``shape``, or ``None`` when it conforms."""
    errors = sorted(_validator(shape).iter_errors(doc), key=lambda e: list(e.absolute_path))
    if not errors:
        return None
    e = errors[0]
    where = "/".join(str(p) for p in e.absolute_path) or "(root)"
    return f"{where}: {e.message}"


# ── text hygiene ────────────────────────────────────────────────────────────────────────────────
def clean_text(value, limit: int) -> Optional[str]:
    if value is None:
        return None
    s = _CONTROL.sub("", str(value)).strip()
    return s[:limit]


def _iso(dt) -> Optional[str]:
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical(doc) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


# ── write ───────────────────────────────────────────────────────────────────────────────────────
# NO JOIN OR INVITE TOKEN LEAVES IN A BUNDLE (format 1.1). A page, a note or an annotation can hold
# a workspace invite link or a meeting link with its passcode; a bundle is a file that travels, so
# the value of every such query parameter is replaced in every text part the writer packs. Found in
# a real export (2026-10-14): a live workspace invite link in a project page.
_TOKEN_PARAM = re.compile(
    r"([?&](?:i|invite|invite_token|token|access_token|pwd|passcode|password|tk|key|sig|signature)=)"
    r"[^&\s\"'<>()\[\]`]+", re.IGNORECASE)
REDACTED = "[removed]"


def redact_tokens(text: str) -> str:
    """``text`` with the value of every join/invite token query parameter replaced."""
    return _TOKEN_PARAM.sub(lambda m: m.group(1) + REDACTED, text)


def _redact_bytes(data: bytes) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    clean = redact_tokens(text)
    return data if clean == text else clean.encode("utf-8")


def write_bundle(
    *,
    meeting: dict,
    transcript: dict,
    annotations: dict,
    media: "list[MediaBlob]",
    bundle_id: str,
    exported_at: str,
    deployment_id: str,
    source_meeting_id: int,
    workspace: "list[tuple[str, bytes]]" = (),
    notes_page: Optional[bytes] = None,
) -> bytes:
    """The archive for one meeting. Deterministic: the same inputs give the same bytes (entries in a
    fixed order, one fixed timestamp), which is what lets the goldens be byte-for-byte."""
    for shape, doc in (("Meeting", meeting), ("Transcript", transcript), ("Annotations", annotations)):
        reason = conform(shape, doc)
        if reason:
            raise ValueError(f"export produced a non-conforming {shape}: {reason}")
    parts: list = [
        ("meeting.json", "meeting", _canonical(meeting), zipfile.ZIP_DEFLATED),
        ("transcript.json", "transcript", _canonical(transcript), zipfile.ZIP_DEFLATED),
        ("annotations.json", "annotations", _redact_bytes(_canonical(annotations)), zipfile.ZIP_DEFLATED),
    ]
    if notes_page is not None:
        _check_notes(notes_page)
        parts.append(("notes.md", "notes", _redact_bytes(notes_page), zipfile.ZIP_DEFLATED))
    for blob in media:
        parts.append((blob.path, "media", blob.data, zipfile.ZIP_STORED))
    for path, data in sorted(workspace):
        if not path.startswith("workspace/") or not _ENTRY_PATH.match(path):
            raise ValueError(f"not a workspace path a bundle may hold: {path!r}")
        parts.append((path, "workspace", _redact_bytes(data), zipfile.ZIP_DEFLATED))
    manifest = {
        "contract": CONTRACT,
        "format_version": FORMAT_VERSION,
        "bundle_id": bundle_id,
        "exported_at": exported_at,
        "source": {"deployment_id": deployment_id, "meeting_id": int(source_meeting_id)},
        "files": [
            {"path": p, "role": r, "bytes": len(b), "sha256": sha256(b).hexdigest()}
            for p, r, b, _ in parts
        ],
    }
    reason = conform("Manifest", manifest)
    if reason:
        raise ValueError(f"export produced a non-conforming Manifest: {reason}")
    return _zip([("manifest.json", _canonical(manifest), zipfile.ZIP_DEFLATED)]
                + [(p, b, m) for p, _r, b, m in parts])


def _zip(entries) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data, method in entries:
            info = zipfile.ZipInfo(name, date_time=_ZIP_EPOCH)
            info.compress_type = method
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.create_system = 3
            zf.writestr(info, data)
    return out.getvalue()


def _check_notes(data: bytes) -> str:
    """notes.md is UTF-8 text, at most 1 MiB, with no NUL — a page, never a binary in disguise."""
    if len(data) > MAX_NOTES_PAGE_BYTES:
        raise BundleRefused("too_large", f"notes.md is {len(data)} bytes (max {MAX_NOTES_PAGE_BYTES})")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise BundleRefused("invalid_part", "notes.md is not UTF-8 text")
    if "\x00" in text:
        raise BundleRefused("invalid_part", "notes.md contains a NUL byte")
    return text


# ── the parts archive: what agent-api hands an export ─────────────────────────────────────────
def write_parts(workspace: "list[tuple[str, bytes]]", notes_page: Optional[bytes]) -> bytes:
    """The workspace tree and the notes page as one deterministic zip — no manifest: it is not a
    bundle, only the two parts the bundle's writer places into one."""
    entries = []
    if notes_page is not None:
        _check_notes(notes_page)
        entries.append(("notes.md", notes_page, zipfile.ZIP_DEFLATED))
    for path, data in sorted(workspace):
        if not path.startswith("workspace/") or not _ENTRY_PATH.match(path):
            raise ValueError(f"not a workspace path a bundle may hold: {path!r}")
        entries.append((path, data, zipfile.ZIP_DEFLATED))
    return _zip(entries)


def read_parts(raw: "Union[bytes, BinaryIO]") -> "tuple[list, Optional[bytes]]":
    """``(workspace [(path, bytes)], notes_page bytes | None)`` from a parts archive (bytes, or a
    seekable file such as ``spool`` returns), under the same entry rules and caps as a bundle, or
    :class:`BundleRefused`."""
    size = _source_size(raw)
    if size > MAX_PARTS_BYTES:
        raise BundleRefused("too_large", f"the parts archive is {size} bytes (max {MAX_PARTS_BYTES})")
    zf, infos = _open_checked(raw)
    workspace, notes = [], None
    for info in infos:
        name = info.filename
        if name == "notes.md":
            notes = _inflate(zf, info, MAX_NOTES_PAGE_BYTES)
            _check_notes(notes)
        elif name.startswith("workspace/"):
            workspace.append((name, _inflate(zf, info, MAX_WORKSPACE_FILE_BYTES)))
        else:
            raise BundleRefused("manifest_mismatch", f"{name!r} is not a part an export takes")
    return sorted(workspace), notes


# ── read ────────────────────────────────────────────────────────────────────────────────────────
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
    if name != "manifest.json" and not _ENTRY_PATH.match(name):
        return "unsafe_path", f"{name!r} is not a path a meeting bundle may hold"
    return None


def _cap_for(name: str) -> int:
    if name == "notes.md":
        return MAX_NOTES_PAGE_BYTES
    if name.endswith(".json") and "/" not in name:
        return MAX_JSON_PART_BYTES
    if name.startswith("workspace/"):
        return MAX_WORKSPACE_FILE_BYTES
    return MAX_TOTAL_UNCOMPRESSED


def _read_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int, *, keep: bool = True) -> "tuple":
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


def _inflate(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    return _read_bounded(zf, info, cap)[0]


def _source_size(source: "Union[bytes, BinaryIO]") -> int:
    if isinstance(source, (bytes, bytearray, memoryview)):
        return len(source)
    here = source.tell()
    end = source.seek(0, io.SEEK_END)
    source.seek(here)
    return end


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


def _open_checked(raw: "Union[bytes, BinaryIO]") -> "tuple[zipfile.ZipFile, list]":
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
        cap = _cap_for(info.filename)
        if info.file_size > cap:
            raise BundleRefused("too_large", f"{info.filename!r} declares {info.file_size} bytes (max {cap})")
        total += info.file_size
        if (info.compress_type == zipfile.ZIP_DEFLATED and info.file_size > _RATIO_FLOOR
                and info.file_size > MAX_INFLATION_RATIO * max(info.compress_size, 1)):
            raise BundleRefused("too_large", f"{info.filename!r} inflates more than {MAX_INFLATION_RATIO}:1")
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise BundleRefused("too_large", f"the bundle inflates to {total} bytes (max {MAX_TOTAL_UNCOMPRESSED})")
    return zf, infos


def read_bundle(raw: "Union[bytes, BinaryIO]") -> ParsedBundle:
    """Validate an archive (bytes, or a seekable file such as ``spool`` returns) end to end and
    return its parts, or raise :class:`BundleRefused`. Media is verified as a stream and not held:
    each ``MediaBlob.load()`` reads it again from ``raw``, so ``raw`` stays open while it is stored."""
    size = _source_size(raw)
    if size > MAX_BUNDLE_BYTES:
        raise BundleRefused("too_large", f"the bundle is {size} bytes (max {MAX_BUNDLE_BYTES})")
    zf, infos = _open_checked(raw)
    seen = {i.filename for i in infos}
    if "manifest.json" not in seen:
        raise BundleRefused("not_a_bundle", "the archive has no manifest.json")

    by_name = {i.filename: i for i in infos}
    manifest = _load_json("manifest.json", _inflate(zf, by_name["manifest.json"], MAX_JSON_PART_BYTES))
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
        expected = dict(_ROLE_FOR).get(path) or path.split("/", 1)[0]
        if f["role"] != expected:
            raise BundleRefused("manifest_mismatch", f"{path!r} is listed as role {f['role']!r}, not {expected!r}")
    for required in ("meeting.json", "transcript.json"):
        if required not in listed:
            raise BundleRefused("manifest_mismatch", f"a bundle must carry {required}")

    blobs: dict = {}
    heads: dict = {}
    for path, f in listed.items():
        data, length, digest, head = _read_bounded(zf, by_name[path], _cap_for(path),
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
    notes_page = _check_notes(blobs["notes.md"]) if "notes.md" in blobs else None
    return ParsedBundle(manifest=manifest, meeting=meeting, transcript=transcript,
                        annotations=annotations, media=media, workspace=workspace,
                        notes_page=notes_page)


def _media_loader(zf: zipfile.ZipFile, info: zipfile.ZipInfo, listed: dict) -> Callable[[], bytes]:
    def load() -> bytes:
        data, length, digest, _head = _read_bounded(zf, info, _cap_for(info.filename))
        if length != listed["bytes"] or digest != listed["sha256"]:
            raise BundleRefused("hash_mismatch", f"{info.filename!r} changed after it was verified")
        return data
    return load


# ── intake: how an importer takes an upload ─────────────────────────────────────────────────────
async def spool(chunks: AsyncIterator[bytes], cap: int, declared: Optional[str] = None) -> BinaryIO:
    """The upload as a seekable temporary file — in memory up to ``SPOOL_IN_MEMORY_BYTES``, on disk
    past it — refused (``too_large``) on the declared length first, then on the bytes actually
    received, so a client that lies about Content-Length is cut off too. The caller closes it."""
    if declared and declared.isdigit() and int(declared) > cap:
        raise BundleRefused("too_large", f"the upload is {declared} bytes (max {cap})")
    out = tempfile.SpooledTemporaryFile(max_size=SPOOL_IN_MEMORY_BYTES)
    received = 0
    try:
        async for chunk in chunks:
            received += len(chunk)
            if received > cap:
                raise BundleRefused("too_large", f"the upload exceeds {cap} bytes")
            out.write(chunk)
    except BaseException:
        out.close()
        raise
    out.seek(0)
    return out


class IntakeSlots:
    """At most ``limit`` archives read at once in this process. A caller past the limit is refused
    (``busy``) at once rather than queued: a queue of half-received uploads is the same memory and
    disk the limit exists to bound."""

    def __init__(self, limit: Optional[int] = None):
        self.limit = MAX_CONCURRENT_INTAKES if limit is None else limit
        self._held = 0
        self._lock = threading.Lock()

    def __enter__(self) -> "IntakeSlots":
        with self._lock:
            if self._held >= self.limit:
                raise BundleRefused("busy", f"this server is already reading {self.limit} archives; retry shortly")
            self._held += 1
        return self

    def __exit__(self, *exc) -> None:
        with self._lock:
            self._held -= 1
