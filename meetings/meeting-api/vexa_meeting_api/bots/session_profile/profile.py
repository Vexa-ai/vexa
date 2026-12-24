"""What a stored browser session may contain: the paths and size limits of session-profile.v1."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

#: The contract's sealed schema, a verbatim copy; a parity check fails when it differs from the
#: contract. Everything below is read from it.
CONTRACT_FILE = Path(__file__).with_name("session-profile.v1.schema.json")
CONTRACT: dict[str, Any] = json.loads(CONTRACT_FILE.read_text(encoding="utf-8"))

#: ``$defs.SessionProfile``: ``files``, ``leveldbDirs``, ``leveldbFile``, ``maxFileBytes``,
#: ``maxTotalBytes``, ``maxFiles``.
SESSION_PROFILE: dict[str, Any] = CONTRACT["$defs"]["SessionProfile"]["const"]

#: The contract's two routes, read from its ``x-routes``: the bot's write-back and its restore.
SESSION_WRITEBACK_ROUTE: str = next(
    r["path"] for r in CONTRACT["x-routes"] if r["method"] == "PUT" and r["request"] == "WritebackBody")
SESSION_RESTORE_ROUTE: str = next(
    r["path"] for r in CONTRACT["x-routes"] if r["method"] == "GET" and r["response"] == "WritebackBody")

MAX_FILE_BYTES: int = int(SESSION_PROFILE["maxFileBytes"])
MAX_TOTAL_BYTES: int = int(SESSION_PROFILE["maxTotalBytes"])
MAX_FILES: int = int(SESSION_PROFILE["maxFiles"])
#: The largest body a complete profile can need: every byte base64-encoded, plus the JSON framing of
#: ``MAX_FILES`` entries. A body over this is refused before it is parsed.
MAX_BODY_BYTES: int = ((MAX_TOTAL_BYTES + 2) // 3) * 4 + MAX_FILES * 1024 + 4096

#: Under a profile's root in the deployment's store, the files live in this folder.
BROWSER_DATA_DIR = "browser-data"

_FILES = frozenset(SESSION_PROFILE["files"])
_LEVELDB_DIRS = frozenset(SESSION_PROFILE["leveldbDirs"])
_LEVELDB_FILE = re.compile(SESSION_PROFILE["leveldbFile"])


def profile_path_refusal(path: Any) -> Optional[str]:
    """Why ``path`` is not a profile path, or None when it is one. A path is in the profile when it is
    listed in ``files``, or its parent is one of ``leveldbDirs`` and its name matches ``leveldbFile``.
    Everything else (extensions, caches, nested paths, names that climb out) is refused."""
    if not isinstance(path, str) or not path:
        return "is not a path"
    if len(path) > 512:
        return "is longer than 512 characters"
    if any(ord(c) < 0x20 or c == "\x7f" for c in path):
        return "contains a control character"
    if "\\" in path:
        return "contains a backslash"
    if path.startswith("/"):
        return "is absolute"
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "has an empty, '.' or '..' segment"
    if path in _FILES:
        return None
    if "/".join(parts[:-1]) in _LEVELDB_DIRS and _LEVELDB_FILE.fullmatch(parts[-1]):
        return None
    return "is not part of the session profile"


def is_profile_path(path: Any) -> bool:
    return profile_path_refusal(path) is None
