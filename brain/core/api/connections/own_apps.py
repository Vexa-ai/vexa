"""A service a person connects with their own OAuth app: the page, and the provider's return."""

import hashlib
import hmac
import json
import re
import threading
import time
import urllib.parse

from core.api.connections import calls as connections_calls
from core.api.connections import own_keys
from core.api.records import batch
from core.api.request import errors
from core.api.signin import config
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session as signin_session

# The same page and the same yes as a key, with one more hop: the person pastes their app's client id and secret (the secret goes from
# this form to the broker in their own call and is kept, logged and shown nowhere), the broker answers the provider's consent URL
# for the provider its package declared (the person never names an endpoint), and the provider sends them back to
# /api/auth/callback/own, which this core forwards, as the person who started it, to the broker. Which provider, which scopes, which
# calls: the broker's view, from a reviewed pin. The core names none.
CALLBACK = "/api/auth/callback/own"
OSTATE = r"vxo_[A-Za-z0-9_-]{16,128}"
CLIENT = r"[A-Za-z0-9._@:-]{1,256}"
OUSED_LK = threading.Lock()
OUSED: dict = {}                           # callback states already used (15 min): this process only
OSECONDS = 600


def ocookie():
    return connections_calls.CFG["cookie"] + "-own"


def okey():
    return hmac.new(connections_calls.CFG["k"], b"own-oauth", hashlib.sha256).digest()


def oauth_form(h, v, options, ticket, why="", chosen="me"):
    pick = "".join("<label><input type=radio name=who value='%s'%s>%s</label>" % (own_keys.E(i), " checked" if i == chosen else "", own_keys.E(n))
                  for i, n in [("me", "Only me")] + [(g, n if n.lower().startswith("my team") else "My team: " + n) for g, n in options])
    calls = "".join("<li>GET https://%s%s%s<br>%s</li>" % (own_keys.E(v["host"]), own_keys.E(c["path"]), (" · " + own_keys.E(", ".join(c["args"]))) if c["args"] else "",
                                                          own_keys.E(c["reads"])) for c in v["calls"])
    have = v.get("client") if isinstance(v.get("client"), dict) else None
    return own_keys.doc(h, "Connect " + v["title"], (
        "%s<p>%s</p><dl><dt>It can</dt><dd>%s</dd><dt>Used only with</dt><dd>%s</dd></dl>"
        "<details><summary>What it calls</summary><ul>%s</ul></details>%s"
        "<p class=why>In your OAuth app, set this redirect URI:<br><b>%s</b></p>"
        "<form method=post autocomplete=off><input type=hidden name=hash value='%s'><input type=hidden name=nonce value='%s'>"
        "<input type=hidden name=token value='%s'><label class=name for=cid>Client ID</label>"
        "<input id=cid type=text name=client_id required maxlength=256 value='%s' autocomplete=off spellcheck=false autocapitalize=off>"
        "<label class=name for=sec>Client secret</label>"
        "<input id=sec type=password name=client_secret %smaxlength=512 autocomplete=off spellcheck=false autocapitalize=off>"
        "<p class=soft>%s</p><fieldset><legend>Who can use it</legend>%s"
        "<p class=soft>Your team can use it and see what it reads, never the secret or a token.</p></fieldset>"
        "<p class=soft>No one can read the secret back, not even you.</p><button type=submit>Connect</button></form>") % (
            "<p class='why warn'>%s</p>" % own_keys.E(v["warning"]) if v.get("warning") else "", own_keys.E(v["why"]),
            own_keys.E(", ".join(v.get("scopes") or [])), own_keys.E(v["host"]), calls,
            "<p class=why role=alert>%s</p>" % own_keys.E(why) if why else "", own_keys.E(v["redirect_uri"]), own_keys.E(v["hash"]), own_keys.E(ticket[0]), own_keys.E(ticket[1]),
            own_keys.E(have["client_id"]) if have else "", "" if have else "required ",
            "A secret is kept from %s: leave it empty to keep it." % own_keys.E(str(have.get("at", ""))) if have else "", pick))


def _oauth_input(f, v, options, sid, rid):
    """-> (why it is refused or None, client id, secret, team, hash)"""
    if not own_keys.spend(sid, rid, round_trip.first(f, "nonce"), round_trip.first(f, "token")):
        return "This page was already used, or is from somewhere else. Nothing was sent. Paste them again.", None, None, None, None
    cid, sec = round_trip.first(f, "client_id") or "", round_trip.first(f, "client_secret") or ""
    who, seen = round_trip.first(f, "who") or "me", round_trip.first(f, "hash") or ""
    why = None
    if not re.fullmatch(CLIENT, cid): why = "That isn't a client ID. Nothing was sent."
    elif len(sec) > 512 or (not sec and not isinstance(v.get("client"), dict)): why = "Paste the client secret. Nothing was sent."
    elif who != "me" and who not in dict(options): why = "You're no longer in that team. Choose again."
    return why, cid, sec, who, seen


def _oauth_state(v, st, r):
    """-> (the provider's consent URL, its state) when the answer is a valid start, else (None, None)"""
    url = r.get("authorize_url") if st == 200 and isinstance(r, dict) and r.get("status") == "authorize" else None
    base = v.get("authorize_base")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query) if isinstance(url, str) else {}
    state = (q.get("state") or [None])[0] if len(q.get("state") or []) == 1 else None
    if not (isinstance(base, str) and base.startswith("https://") and isinstance(url, str) and url.startswith(base + "?")
            and isinstance(state, str) and re.fullmatch(OSTATE, state)): return None, None
    return url, state


def oauth_page(h, m, raw, me, sid, rid, v, broker, broker_id):
    """GET the form; POST it: the broker keeps the client and answers the provider's consent address, which this page opens"""
    options = own_keys.teams(me)
    def again(why="", chosen="me"): return oauth_form(h, v, options, own_keys.fresh(sid, rid), why, chosen)
    if m == "GET": return again()
    try: f = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), max_num_fields=7)
    except ValueError: f = {}
    why, cid, sec, who, sn = _oauth_input(f, v, options, sid, rid)
    if why: return again(why)
    link = [{"op": "link", "src": broker_id, "dst": rid, "kind": "see"}]
    had = own_keys.broker_sees(me, broker_id, rid)
    try:
        if not had: batch.write(me, link)
    except errors.Fail: return again("We couldn't save your choice. Nothing was saved. Try again.", who)
    st, r = broker("/api/own/%s/connect" % rid, {"client_id": cid, "client_secret": sec, "group": None if who == "me" else who,
                                                 "group_name": dict(options).get(who), "hash": sn})
    sec = None
    go, state = _oauth_state(v, st, r)
    if state is None:
        try:
            if not had: batch.write(me, [dict(link[0], op="unlink")])
        except errors.Fail: pass
        if st == 404: return own_keys.gone(h)
        if isinstance(r, dict) and r.get("status") == "refused" and isinstance(r.get("why"), str): return again(r["why"] + " Nothing was saved.", who)
        return again("We couldn't start the connection. Nothing was saved. Try again.", who)
    b = {"p": me, "s": sid, "r": rid, "w": None if who == "me" else who, "n": bool(had),
         "h": hashlib.sha256(state.encode()).hexdigest(), "t": int(time.time()), "g": config.CFG["gen"]}
    c = round_trip.cookie(config.CFG, ocookie(), sealed_values.seal(okey(), b), OSECONDS, "Lax")
    body = ("<!doctype html><meta charset=utf-8><meta name=referrer content=no-referrer><meta http-equiv=refresh content='0;url=%s'>"
            "<title>Connecting</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'><p><a href='%s'>Continue to %s</a></p></body>"
            % (own_keys.E(go), own_keys.E(go), own_keys.E(v["title"])))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8", headers=[x for x in signin_session.OWN if x[0] != "Cache-Control"]
                  + [("Cache-Control", "no-store"), c])


def _callback_valid(c, state):
    return (isinstance(c, dict) and c.get("g") == config.CFG["gen"] and isinstance(c.get("t"), int) and time.time() - c["t"] <= OSECONDS
            and isinstance(state, str) and re.fullmatch(OSTATE, state) and isinstance(c.get("h"), str)
            and hmac.compare_digest(c["h"], hashlib.sha256(state.encode()).hexdigest())
            and isinstance(c.get("p"), str) and isinstance(c.get("s"), str) and isinstance(c.get("r"), str) and re.fullmatch(own_keys.UUID, c["r"]))


def _callback_used(c):
    """True when this state was used already; else marks it used"""
    with OUSED_LK:
        now = time.time()
        for k in [k for k, t in OUSED.items() if now - t > 900]: del OUSED[k]
        if c["h"] in OUSED: return True
        OUSED[c["h"]] = now
    return False


def _callback_failed(c, a, again):
    if not c.get("n"):
        bid = connections_calls.broker_identity()
        try:
            if isinstance(bid, str) and re.fullmatch(own_keys.UUID, bid): batch.write(c["p"], [{"op": "unlink", "src": bid, "dst": c["r"], "kind": "see"}])
        except errors.Fail: pass
    why = a.get("why") if isinstance(a, dict) and a.get("status") == "refused" and isinstance(a.get("why"), str) else None
    return (why + " " if why else "") + again


def callback(h, q):
    """GET /api/auth/callback/own: the provider's return, forwarded, as the person who started it, to the broker"""
    again = "It was not connected. Go back to Claude and ask for the link again."
    bad = signin_session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin_session.OWN + [("Connection", "close")])
    if h.command != "GET": return h.send(405, {"error": "GET only"}, headers=signin_session.OWN + [("Allow", "GET")])
    gone_c = [round_trip.cookie(config.CFG, ocookie(), "", 0, "Lax")]
    def refuse(why=again): return doc_h(h, "Not connected", "<p>%s</p>" % own_keys.E(why), 400, gone_c)
    if not connections_calls.CFG: return refuse()
    c = sealed_values.unseal(okey(), signin_session.cookies(h).get(ocookie()) or "")
    state, code, err = round_trip.first(q, "state"), round_trip.first(q, "code"), round_trip.first(q, "error")
    if not _callback_valid(c, state): return refuse()
    with signin_session.LOCK: out = c["s"] in signin_session.REVOKED
    if out: return refuse()
    if _callback_used(c): return refuse()
    fwd = {"state": state}
    if isinstance(code, str) and len(code) <= 2048: fwd["code"] = code
    if isinstance(err, str) and len(err) <= 200: fwd["error"] = err
    st, a = connections_calls.call(connections_calls.CFG, "human", c["p"], c["s"], "POST", "/api/own/callback", json.dumps(fwd).encode(), timeout=own_keys.WAIT)
    ok = st == 200 and isinstance(a, dict) and a.get("status") == "connected" and a.get("rid") == c["r"]
    if not ok: return refuse(_callback_failed(c, a, again))
    title = a.get("title") if isinstance(a.get("title"), str) else "It"
    if c.get("w"):
        try: batch.write(c["p"], [{"op": "link", "src": c["w"], "dst": c["r"], "kind": "see"}])
        except errors.Fail: return doc_h(h, title + " is connected", "<p>It works, for you only: we couldn't share it with that team. Ask Claude to try again.</p>", 200, gone_c)
    return doc_h(h, title + " is connected", "<p>It works. Go back to Claude and say it's done.</p>", 200, gone_c)


def doc_h(h, title, inner, status, extra):
    b = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>%s</title>"
         "<style>%s</style><main><h1>%s</h1>%s</main></html>" % (own_keys.E(title), own_keys.CSS, own_keys.E(title), inner)).encode()
    return h.send(status, raw=b, ctype="text/html; charset=utf-8", headers=[x for x in signin_session.OWN if x[0] != "Cache-Control"]
                  + [("Cache-Control", "no-store")] + extra)
