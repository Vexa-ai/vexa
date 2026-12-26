"""One assembled domain whose routes take typed arguments: a closed nested object, a list, open objects."""
import httpx

from vexa_mcp import create_app

_STR = {"anyOf": [{"type": "string"}, {"type": "null"}]}


def _closed(props):
    return {"type": "object", "additionalProperties": False, "properties": props}


def _opt(schema):
    return {"anyOf": [schema, {"type": "null"}]}


SCHEMAS = {
    "OAuthSpec": _closed({"authorize_url": _STR, "token_url": _STR}),
    "FieldSpec": _closed({"name": {"type": "string"}, "label": {"type": "string"}}),
    "SetupSpec": _closed({
        "endpoint": _STR, "header": _STR,
        "oauth": _opt({"$ref": "#/components/schemas/OAuthSpec"}),
        "fields": {"type": "array", "items": {"$ref": "#/components/schemas/FieldSpec"}}}),
    "ConnectBody": {"type": "object", "properties": {
        "provider": {"type": "string"}, "label": _STR,
        "setup": _opt({"$ref": "#/components/schemas/SetupSpec"})}},
    "RecordBody": {"type": "object", "properties": {
        "name": {"type": "string"},
        "facts": _opt({"type": "array", "items": {"type": "string"}}),
        "fields": _opt({"type": "object", "additionalProperties": True}),
        "dates": _opt({"type": "object", "additionalProperties": True})}},
}
TOOLS = {"connection_request": ("ConnectBody", ["provider", "label", "setup"]),
         "record_upsert": ("RecordBody", ["name", "facts", "fields", "dates"])}
MANIFEST = {
    "contract": "mcp.tools.v1", "domain": "meetings", "source": "oss", "owner": "meetings/meeting-api",
    "base_url_env": "MEETING_API_URL", "served_at": "/.well-known/mcp-tools.json", "depends_on": ["identity"],
    "forward": {"edge_prefix": "/", "upstream_prefix": "/"},
    "tools": [{"name": n, "identity": "user", "auth": "subject", "requires": ["identity", "meetings"],
               "route": {"method": "POST", "path": f"/{n}"}, "arguments": args}
              for n, (_, args) in TOOLS.items()]}
OPENAPI = {"openapi": "3.1.0", "components": {"schemas": SCHEMAS}, "paths": {
    f"/{n}": {"post": {"summary": n, "requestBody": {"content": {"application/json": {
        "schema": {"$ref": f"#/components/schemas/{body}"}}}}}} for n, (body, _) in TOOLS.items()}}


def app(seen):
    def discovery(request):
        if str(request.url) == "http://meetings/.well-known/mcp-tools.json":
            return httpx.Response(200, json=MANIFEST)
        if str(request.url) == "http://meetings/openapi.json":
            return httpx.Response(200, json=OPENAPI)
        return httpx.Response(404)

    def upstream(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    return create_app("http://gateway.test", transport=httpx.MockTransport(upstream),
                      assembly_env={"ADMIN_API_URL": "http://identity", "MEETING_API_URL": "http://meetings"},
                      assembly_transport=httpx.MockTransport(discovery))
