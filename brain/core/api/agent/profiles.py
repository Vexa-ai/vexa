"""Which of a person's own model connections a job uses."""
from agent.core_door import body


def selection(profiles, person, role):
    own = {}
    for node in profiles:
        if node["by"] != person:
            continue
        p = body(node)
        if not isinstance(p, dict):
            continue
        if p.get("kind") == "ModelProfile" and p.get("role") in (role, "default"):
            if not all(isinstance(p.get(k), str) and p[k] for k in ("connection", "model")):
                return None
            own.setdefault(p["role"], []).append((p["connection"], p["model"]))
    matches = own.get(role, own.get("default", []))
    return matches[0] if len(matches) == 1 else None
