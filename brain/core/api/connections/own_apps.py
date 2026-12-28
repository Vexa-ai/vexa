"""A service a person connects with their own OAuth app: the page, and the provider's return."""

import hashlib
import hmac
import json
import re
import time
import urllib.parse

from core.api.connections import broker_sight
from core.api.connections import calls as connections_calls
from core.api.connections import key_form
from core.api.connections import calls as names
from core.api.connections import own_keys
from core.api.connections import connect_page
from core.api.records import batch
from core.api.request import errors
from core.api.signin import config
from core.api.signin import ended as signin_ended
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


def ocookie():
    return connections_calls.CFG["cookie"] + "-own"


def okey():
    return hmac.new(connections_calls.CFG["k"], b"own-oauth", hashlib.sha256).digest()


def oauth_form(h, v, options, ticket, why="", chosen="me"):
    pick = key_form.team_choice(options, chosen)
    calls = "".join("<li>GET https://%s%s%s<br>%s</li>" % (connect_page.E(v["host"]), connect_page.E(c["path"]), (" · " + connect_page.E(", ".join(c["args"]))) if c["args"] else "",
                                                          connect_page.E(c["reads"])) for c in v["calls"])
    have = v.get("client") if isinstance(v.get("client"), dict) else None
    return connect_page.doc(h, "Connect " + v["title"], (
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
            "<p class='why warn'>%s</p>" % connect_page.E(v["warning"]) if v.get("warning") else "", connect_page.E(v["why"]),
            connect_page.E(", ".join(v.get("scopes") or [])), connect_page.E(v["host"]), calls,
            "<p class=why role=alert>%s</p>" % connect_page.E(why) if why else "", connect_page.E(v["redirect_uri"]), connect_page.E(v["hash"]), connect_page.E(ticket[0]), connect_page.E(ticket[1]),
            connect_page.E(have["client_id"]) if have else "", "" if have else "required ",
            "A secret is kept from %s: leave it empty to keep it." % connect_page.E(str(have.get("at", ""))) if have else "", pick))


def _oauth_input(f, v, options, sid, rid):
    """-> (why it is refused or None, client id, secret, team, hash)"""
    if not key_form.spend(sid, rid, round_trip.first(f, "nonce"), round_trip.first(f, "token")):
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
    def again(why="", chosen="me"): return oauth_form(h, v, options, key_form.fresh(sid, rid), why, chosen)
    if m == "GET": return again()
    try: f = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), max_num_fields=7)
    except ValueError: f = {}
    why, cid, sec, who, sn = _oauth_input(f, v, options, sid, rid)
    if why: return again(why)
    had = broker_sight.sees(me, broker_id, rid)
    try:
        if not had: broker_sight.give(me, broker_id, rid)
    except errors.Fail: return again("We couldn't save your choice. Nothing was saved. Try again.", who)
    st, r = broker("/api/own/%s/connect" % rid, {"client_id": cid, "client_secret": sec, "group": None if who == "me" else who,
                                                 "group_name": dict(options).get(who), "hash": sn})
    sec = None
    go, state = _oauth_state(v, st, r)
    if state is None:
        kept = broker_sight.after_failure(me, broker_id, rid, had)
        if st == 404: return own_keys.gone(h)
        if isinstance(r, dict) and r.get("status") == "refused" and isinstance(r.get("why"), str): return again(r["why"] + " Nothing was saved." + kept, who)
        return again("We couldn't start the connection. Nothing was saved. Try again." + kept, who)
    b = {"p": me, "s": sid, "r": rid, "w": None if who == "me" else who, "b": broker_id, "n": bool(had),
         "h": hashlib.sha256(state.encode()).hexdigest(), "t": int(time.time()), "g": config.CFG["gen"]}
    c = round_trip.cookie(config.CFG, ocookie(), sealed_values.seal(okey(), b), connections_calls.STATE_SECONDS, "Lax")
    body = ("<!doctype html><meta charset=utf-8><meta name=referrer content=no-referrer><meta http-equiv=refresh content='0;url=%s'>"
            "<title>Connecting</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'><p><a href='%s'>Continue to %s</a></p></body>"
            % (connect_page.E(go), connect_page.E(go), connect_page.E(v["title"])))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8", headers=[x for x in signin_session.OWN if x[0] != "Cache-Control"]
                  + [("Cache-Control", "no-store"), c])


def _callback_valid(c, state):
    return (isinstance(c, dict) and c.get("g") == config.CFG["gen"] and isinstance(c.get("t"), int) and time.time() - c["t"] <= connections_calls.STATE_SECONDS
            and isinstance(state, str) and re.fullmatch(OSTATE, state) and isinstance(c.get("h"), str)
            and hmac.compare_digest(c["h"], hashlib.sha256(state.encode()).hexdigest())
            and isinstance(c.get("p"), str) and isinstance(c.get("s"), str) and isinstance(c.get("b"), str) and isinstance(c.get("n"), bool) and isinstance(c.get("r"), str) and re.fullmatch(names.UUID, c["r"]))


def _callback_used(c):
    """True when this state was used already; else marks it used"""
    return connections_calls.used_before("own app", c["h"], connections_calls.STATE_SECONDS)


def _callback_failed(c, a, again):
    """the provider's return did not connect: the broker's sight this try gave is taken back -> what the person is told"""
    kept = broker_sight.after_failure(c["p"], c["b"], c["r"], c["n"])
    why = a.get("why") if isinstance(a, dict) and a.get("status") == "refused" and isinstance(a.get("why"), str) else None
    return (why + " " if why else "") + again + kept


def callback(h, q):
    """GET /api/auth/callback/own: the provider's return, forwarded, as the person who started it, to the broker"""
    again = "It was not connected. Go back to Claude and ask for the link again."
    bad = signin_session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin_session.OWN + [("Connection", "close")])
    if h.command != "GET": return h.send(405, {"error": "GET only"}, headers=signin_session.OWN + [("Allow", "GET")])
    gone_c = [round_trip.cookie(config.CFG, ocookie(), "", 0, "Lax")]
    def refuse(why=again): return connect_page.doc(h, "Not connected", "<p>%s</p>" % connect_page.E(why), 400, extra=gone_c, referrer=None)
    if not connections_calls.CFG: return refuse()
    c = sealed_values.unseal(okey(), signin_session.cookies(h).get(ocookie()) or "")
    state, code, err = round_trip.first(q, "state"), round_trip.first(q, "code"), round_trip.first(q, "error")
    if not _callback_valid(c, state): return refuse()
    out = signin_ended.ended(c["s"])   # signed out since the try began, on any replica
    if out: return refuse()
    if _callback_used(c): return refuse()
    fwd = {"state": state}
    if isinstance(code, str) and len(code) <= 2048: fwd["code"] = code
    if isinstance(err, str) and len(err) <= 200: fwd["error"] = err
    st, a = connections_calls.call(connections_calls.CFG, "human", c["p"], c["s"], "POST", "/api/own/callback", json.dumps(fwd).encode(), timeout=own_keys.WAIT)
    ok = st == 200 and isinstance(a, dict) and a.get("status") == "connected" and a.get("rid") == c["r"]
    if not ok: return refuse(_callback_failed(c, a, again))
    broker_sight.keep(c["p"], c["b"], c["r"])
    title = a.get("title") if isinstance(a.get("title"), str) else "It"
    if c.get("w"):
        try: batch.write(c["p"], [{"op": "link", "src": c["w"], "dst": c["r"], "kind": "see"}])
        except errors.Fail: return connect_page.doc(h, title + " is connected", "<p>It works, for you only: we couldn't share it with that team. Ask Claude to try again.</p>", 200, extra=gone_c, referrer=None)
    return connect_page.doc(h, title + " is connected", "<p>It works. Go back to Claude and say it's done.</p>", 200, extra=gone_c, referrer=None)
