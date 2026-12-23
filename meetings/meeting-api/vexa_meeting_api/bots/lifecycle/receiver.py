"""Checks a body against lifecycle.v1, the contract the bot sends its events by.

The schema is loaded by path, not imported, so what arrives is checked against the published contract itself.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import jsonschema
from referencing import Registry, Resource


def _load_lifecycle_schema() -> dict:
    rel = Path("meetings") / "shared" / "contracts" / "lifecycle.v1" / "lifecycle.schema.json"
    for parent in Path(__file__).resolve().parents:
        candidate = parent / rel
        if candidate.is_file():
            return json.loads(candidate.read_text())
    raise FileNotFoundError(f"monorepo root with {rel} not found")


_SCHEMA = _load_lifecycle_schema()
_REGISTRY = Registry().with_resource(_SCHEMA["$id"], Resource.from_contents(_SCHEMA))


def conforms(obj: Dict[str, Any], shape: str) -> None:
    """Raise `jsonschema.ValidationError` when `obj` is not a `lifecycle.v1#/$defs/<shape>`."""
    jsonschema.Draft202012Validator(
        {"$ref": f"{_SCHEMA['$id']}#/$defs/{shape}"}, registry=_REGISTRY
    ).validate(obj)
