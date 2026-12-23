"""connections_setup.py · the press key, the rights check and a new entry's shape. Every connections global is read as connections.NAME at call time, because the offline checks reassign them."""
import json, re
import connections


def press_key(E, keys):
    if E("BRAIN_BROKER_PRESS_KEY_FILE"):        # the server presses' role key (presses below); unset: the /press/ doors answer as before
        try: keys["press"] = connections.BA.load_key(E("BRAIN_BROKER_PRESS_KEY_FILE"))
        except connections.BA.KeyUnavailable as e: raise SystemExit("refused: BRAIN_BROKER_PRESS_KEY_FILE: %s" % e) from e
        if keys["press"] in (keys["human"], keys["sensors"]): raise SystemExit("refused: the press key must differ from the human and sensors keys (one role, one key)")


def rights_ok(rs):
    return len(rs) <= connections.RIGHTS_MAX and all(isinstance(x, dict) and set(x) == {"group", "kind"}
            and isinstance(x["group"], str) and re.fullmatch(connections.UUID, x["group"]) and x["kind"] in ("see", "change") for x in rs)


def new_entry(d, k, e):
    """one declared entry -> its well-formed {key, body, rights, in}, or None (left out)"""
    if not (isinstance(e, dict) and set(e) in ({"body", "rights"}, {"body", "rights", "in"})): return None
    bd, rs, ins = e["body"], e["rights"], e.get("in", [])
    if not re.fullmatch(connections.ENTRY_KEY, k): return None
    if not (isinstance(bd, dict) and isinstance(bd.get("kind"), str) and len(json.dumps(bd)) <= connections.ENTRY_BODY_CAP): return None
    if not isinstance(rs, list): return None
    rs = list(rs) + [{"group": rk.split(":", 2)[2], "kind": (rv or {}).get("kind") if isinstance(rv, dict) else None}
                     for rk, rv in sorted(d.items()) if rk.startswith("account.right:%s:" % k)]
    if not rights_ok(rs): return None
    if not (isinstance(ins, list) and len(ins) <= connections.RIGHTS_MAX and all(isinstance(x, str) and re.fullmatch(connections.UUID, x) for x in ins)): return None
    return {"key": k, "body": dict(bd), "rights": [{"group": x["group"], "kind": x["kind"]} for x in rs], "in": list(dict.fromkeys(ins))}
