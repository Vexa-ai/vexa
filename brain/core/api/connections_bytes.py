"""connections_bytes.py · the byte door's refusals, its arguments and the copy loop. Every connections global is read as connections.NAME at call time, because the offline checks reassign them."""
import time
import connections


def bytes_refused(h, m, d, conn, call):
    """the refusals before the session is read; True when one was answered"""
    if not d or conn != d["connection"] or call not in d["bytes_calls"]: h.send(404, {"error": "no such path"})
    elif m != "GET": h.send(405, {"error": "GET only"}, headers=[("Allow", "GET")])
    elif int(h.headers.get("Content-Length") or 0): h.send(400, {"error": "no body"})
    elif h.headers.get("Authorization") is not None: h.send(403, {"error": "the browser session only, never a token"})
    elif h.headers.get("Sec-Fetch-Site") != "same-origin": h.send(403, {"error": "this site only"})
    elif h.headers.get("Sec-Fetch-Dest") not in ("audio", "video", "empty"): h.send(403, {"error": "a media element's fetch only"})
    else: return False
    return True


def bytes_args(got, spec, value):
    """the call's args from the node's own fields, plus the path's value; None when a field is not usable"""
    args = {}
    for a, f in spec["bind"].items():
        v = got[2].get(f) if isinstance(got[2], dict) else None
        if isinstance(v, bool) or not ((isinstance(v, int)) or (isinstance(v, str) and v)): return None
        args[a] = v
    args[spec["value"]] = int(value) if value.isdigit() and len(value) <= 15 else value
    return args


def bytes_pipe(h, r, lim):
    try:
        h.send_response(r.status)
        for k in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
            v = r.headers.get(k)
            if v: h.send_header(k, v)
        for k, v in (("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"), ("Content-Disposition", "inline"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = r.status
        sent, until = 0, time.monotonic() + lim["read_seconds"]
        while time.monotonic() < until:
            chunk = r.read(connections.BYTES_CHUNK)
            if not chunk: break
            sent += len(chunk)
            if sent > lim["ceiling"]: break
            h.wfile.write(chunk)
    except (OSError, ValueError): pass
    finally:
        try: r.close()
        except Exception: pass
