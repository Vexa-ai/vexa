"""Whether a part of a bundle fits the contract's schema."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

_SCHEMA_FILE = "meeting-bundle.schema.json"


@lru_cache(maxsize=1)
def _schema() -> dict:
    """The sealed schema: a copy of the contract's own file, held byte-identical to it."""
    return json.loads((Path(__file__).parents[1] / _SCHEMA_FILE).read_text(encoding="utf-8"))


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
