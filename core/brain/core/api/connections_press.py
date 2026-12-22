"""connections_press.py · checks on a press and its answer: names, numbers, targets and the posted form. Every connections global is read as connections.NAME at call time, because the offline checks reassign them."""
import hmac, re, urllib.parse
import connections


def press_ok(n, d):
    if not (isinstance(n, str) and re.fullmatch(connections.NAME, n) and isinstance(d, dict)): return False
    if not all(isinstance(d.get(k), str) and 0 < len(d[k]) <= 200 for k in ("title", "text", "label")): return False
    if d.get("do") == "setup": return isinstance(d.get("provider"), str) and bool(re.fullmatch(r"[a-z][a-z0-9_]{0,40}", d["provider"]))
    return (d.get("do") == "hook" and d.get("scheme") in ("hmac", "token") and isinstance(d.get("spec"), dict)
            and isinstance(d.get("page"), dict) and all(isinstance(d["page"].get(k), str) and len(d["page"][k]) <= 400 for k in ("h1", "lead", "after")))


def server_number_ok(am, taken, fx):
    return (isinstance(am, dict) and isinstance(am.get("field"), str) and re.fullmatch(connections.FIELD, am["field"])
            and am["field"] not in taken and am["field"] not in fx
            and all(isinstance(am.get(k), int) and not isinstance(am.get(k), bool) and 1 <= am[k] <= 10000000
                    for k in ("min", "max")) and am["min"] <= am["max"])


def server_press_ok(n, d, taken):
    if not (isinstance(n, str) and re.fullmatch(connections.NAME, n) and isinstance(d, dict)): return False
    if not (isinstance(d.get("call"), str) and re.fullmatch(connections.CALL, d["call"])): return False
    if not all(isinstance(d.get(k), str) and 0 < len(d[k]) <= 200 for k in ("title", "text", "label")): return False
    fx = d.get("fixed") if d.get("fixed") is not None else {}
    if not (isinstance(fx, dict) and all(isinstance(a, str) and re.fullmatch(connections.FIELD, a) and a not in taken
                                         and isinstance(b, str) and re.fullmatch(connections.VALUE, b) for a, b in fx.items())): return False
    am = d.get("number")
    return am is None or server_number_ok(am, taken, fx)


def server_target_ok(key, tf, hosts, window):
    return (isinstance(key, str) and re.fullmatch(connections.NAME, key) and isinstance(tf, str) and re.fullmatch(connections.FIELD, tf) and tf != "request"
            and isinstance(hosts, list) and hosts and all(isinstance(x, str) and re.fullmatch(connections.HOST, x) for x in hosts)
            and isinstance(window, int) and not isinstance(window, bool) and 60 <= window <= 3600)


def answered_ok(d, a):
    u = a.get("url")
    if u is not None:
        s = urllib.parse.urlsplit(u) if isinstance(u, str) and len(u) <= 2048 else None
        try: port = s.port if s else None
        except ValueError: s = None
        if s and s.scheme == "https" and s.hostname in d["hosts"] and s.username is None and port is None and not re.search(r"[\s\x00-\x1f\\]", u):
            return 200, {"url": u}
        return 502, {"error": "the broker's address is not on a declared host"}
    if isinstance(a.get("state"), str) and re.fullmatch(connections.STATE, a["state"]): return 200, {"status": a["state"]}
    return 502, {"error": "the broker's answer has no address and no state"}


def press_input(h, cfg, sess, pr):
    """the press form's fields -> (nonce, number); None when it answered a refusal"""
    n = int(h.headers.get("Content-Length") or 0)
    if n > connections.FORM_CAP: h.close_connection = True; h.send(413, {"error": "too large"}, headers=connections.signin.OWN + [("Connection", "close")]); return None
    raw = h.rfile.read(n) if n else b""
    try: f = urllib.parse.parse_qs(raw.decode("ascii"), keep_blank_values=True, strict_parsing=bool(raw), max_num_fields=4)
    except (ValueError, UnicodeDecodeError): h.send(400, {"error": "the press is a form: token, nonce, and number when it takes one"}, headers=connections.signin.OWN); return None
    if any(len(v) != 1 for v in f.values()) or set(f) - {"token", "nonce", "number"} or ("number" in f) != bool(pr.get("number")):
        h.send(400, {"error": "the press is a form: token, nonce, and number when it takes one"}, headers=connections.signin.OWN); return None
    if not hmac.compare_digest((f.get("token") or [""])[0].encode(), connections.press_token(cfg, sess).encode()):
        h.send(403, {"error": "the press token does not match this sign-in: open the press again"}, headers=connections.signin.OWN); return None
    nonce = (f.get("nonce") or [""])[0]
    if not re.fullmatch(connections.NONCE, nonce): h.send(400, {"error": "nonce: the 32 hex characters the form carried"}, headers=connections.signin.OWN); return None
    number, am = None, pr.get("number")
    if am:
        a = f["number"][0]
        if not re.fullmatch(r"[1-9][0-9]{0,8}", a) or not am["min"] <= int(a) <= am["max"]:
            h.send(400, {"error": "number: a whole number from %d to %d" % (am["min"], am["max"])}, headers=connections.signin.OWN); return None
        number = int(a)
    return nonce, number
