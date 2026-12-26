"""What Postgres can store as text: no NUL, no control character in a phrase, no half of a surrogate
pair. The one place that knows it; a row that breaks it fails the whole statement that writes it."""
from __future__ import annotations

import re
from typing import Any, Optional

_NOT_IN_A_PHRASE = re.compile("[\x00-\x1f\ud800-\udfff]")


def text(value: Any, most: Optional[int] = None) -> str:
    """``value`` as text that a row can hold, of at most ``most`` characters when that is given."""
    return str(value)[:most].replace("\x00", "").encode("utf-8", "replace").decode()


def is_storable(value: Any) -> bool:
    """Whether every key and text in a JSON value can be stored."""
    if isinstance(value, str):
        return "\x00" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    if isinstance(value, dict):
        return all(is_storable(k) and is_storable(v) for k, v in value.items())
    return all(map(is_storable, value)) if isinstance(value, list) else True


def is_storable_phrase(phrase: str) -> bool:
    """Whether a phrase of a string list has no control character and no half surrogate."""
    return not _NOT_IN_A_PHRASE.search(phrase)
