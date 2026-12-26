"""What of the brain a model is shown, and which model connection a person chose for a role."""

import json
import uuid


def body(node):
    value = node["body"]
    return json.loads(value) if isinstance(value, str) else value


def public_result(value):
    """Exclude operational fields from records, including serialized JSON bodies."""
    if isinstance(value, dict):
        return {k:public_result(v) for k,v in value.items() if not any(
            term in k.lower() for term in ("secret","password","token","submission","credential","authorization","proof",
                                          "api_key","apikey","cookie","binding","dispatch","_meta","inbox"))}
    if isinstance(value, list):
        return [public_result(item) for item in value]
    if isinstance(value, str) and value.lstrip().startswith(("{","[")):
        try:
            return public_result(json.loads(value))
        except ValueError:
            pass
    return value


def record_ids(value):
    if isinstance(value, list):
        for item in value:
            yield from record_ids(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in ("id", "node", "src", "dst") and isinstance(item, str):
                try:
                    yield str(uuid.UUID(item))
                except ValueError:
                    pass
            elif isinstance(item, (dict, list)):
                yield from record_ids(item)


def selection(profiles, person, role):
    own = {}
    for node in profiles:
        if node["by"] != person:
            continue
        p = body(node)
        if not isinstance(p, dict):
            continue
        if p.get("kind") == "ModelProfile" and p.get("role") in (role, "default"):
            complete = all(isinstance(p.get(k), str) and p[k] for k in ("connection", "model"))
            # a half-filled profile leaves its own role unchosen, never the other
            own.setdefault(p["role"], []).append((p["connection"], p["model"]) if complete else None)
    matches = own.get(role, own.get("default", []))
    return matches[0] if len(matches) == 1 else None
