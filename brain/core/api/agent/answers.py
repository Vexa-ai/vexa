"""What of the brain a model is shown, and which model connection a person chose for a role."""

import json
import uuid


def body(node):
    value = node["body"]
    return json.loads(value) if isinstance(value, str) else value


HIDDEN = ("secret", "password", "token", "submission", "credential", "authorization", "proof", "apikey", "cookie", "binding",
          "dispatch", "inbox", "privatekey", "accesskey", "signature", "session")   # compared with a key folded: lower case, no - _ or space


def hidden(k):
    """whether a key names what a model is never shown, however it is spelt (x-api-key, Private_Key, …)"""
    folded = "".join(ch for ch in str(k).lower() if ch not in "-_ ")
    return str(k).startswith("_meta") or any(term in folded for term in HIDDEN)


def public_result(value):
    """What a model is shown of a value: every key that names a secret or the core's own bookkeeping left out, at any depth, in
    serialized JSON bodies too."""
    if isinstance(value, dict):
        return {k: public_result(v) for k, v in value.items() if not hidden(k)}
    if isinstance(value, list):
        return [public_result(item) for item in value]
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            return public_result(json.loads(value))
        except ValueError:
            return value   # text that only starts like JSON
        except RecursionError:
            return "[not shown: nested too deep to read]"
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
