"""Every tool that takes a meeting platform names, in its description, every platform the tools accept."""
from __future__ import annotations

import httpx

from vexa_mcp import create_app
from vexa_mcp.tool_models import VALID_PLATFORMS


def _platform_fields(schema, path=""):
    """Each `platform` property of a tool's input schema that is a free value, with where it stands."""
    if isinstance(schema, dict):
        props = schema.get("properties") or {}
        field = props.get("platform")
        if isinstance(field, dict) and "enum" not in field and "const" not in field:
            yield path or "platform", field
        for key, value in schema.items():
            yield from _platform_fields(value, f"{path}.{key}" if path else key)
    elif isinstance(schema, list):
        for i, value in enumerate(schema):
            yield from _platform_fields(value, f"{path}[{i}]")


def _described(field: dict) -> str:
    text = field.get("description") or ""
    for option in field.get("anyOf") or []:
        text += " " + (option.get("description") or "")
    return text


def test_every_platform_description_names_every_accepted_platform():
    app = create_app("http://gateway.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    tools = app.state.mcp.tools
    tools = tools.values() if isinstance(tools, dict) else tools
    checked, missing = set(), []
    for tool in tools:
        for where, field in _platform_fields(tool.inputSchema):
            checked.add(tool.name)
            text = _described(field)
            lacking = [p for p in VALID_PLATFORMS if p not in text]
            if lacking:
                missing.append(f"{tool.name} {where}: lacks {', '.join(lacking)}")
    assert not missing, "\n".join(missing)
    assert {"list_meetings", "request_meeting_bot"} <= checked, sorted(checked)
