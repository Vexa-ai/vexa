"""The meeting-bundle.v1 archive: written, read and refused. Bytes in, bytes or a parsed bundle out; no
store, no storage, no HTTP.

The folder's one door.
"""
from vexa_meeting_api.outputs.bundle.archive.intake import IntakeSlots, spool
from vexa_meeting_api.outputs.bundle.archive.limits import MAX_BUNDLE_BYTES, MAX_PARTS_BYTES
from vexa_meeting_api.outputs.bundle.archive.parts import CONTRACT, FORMAT_VERSION, MediaBlob, ParsedBundle
from vexa_meeting_api.outputs.bundle.archive.read import read_bundle, read_parts
from vexa_meeting_api.outputs.bundle.archive.refusal import BundleRefused
from vexa_meeting_api.outputs.bundle.archive.text import clean_text
from vexa_meeting_api.outputs.bundle.archive.write import write_bundle, write_parts

__all__ = [
    "CONTRACT",
    "FORMAT_VERSION",
    "BundleRefused",
    "IntakeSlots",
    "MAX_BUNDLE_BYTES",
    "MAX_PARTS_BYTES",
    "MediaBlob",
    "ParsedBundle",
    "clean_text",
    "read_bundle",
    "read_parts",
    "spool",
    "write_bundle",
    "write_parts",
]
