"""The key form of /panel/connect/<record id>: what the person sees before the yes, their choice of uses and spending, and the save.

The page (own_keys.page) hands a KeyConnection here. The form shows the broker's own view of the record, takes the key, who may use
it and, where the connection asks consent, the uses and a spending limit; the save gives the broker its sight of the record, has the
broker try the key, and only then shares it with a team. Each post carries a one-time token bound to the sign-in session and the
record."""

import hashlib
import hmac
import re
import secrets
import urllib.parse

from core.api.connections import broker_sight
from core.api.connections import calls as connections_calls
from core.api.connections import own_keys
from core.api.connections import connect_page
from core.api.records import batch
from core.api.request import errors
from core.api.signin import round_trip

# A form's one-time nonce is spent for an hour (calls.used_before). It is bound to the person's own sign-in session and this record, so
# only that person's browser holds one, and a replay on another replica is their own key again, tried once more.
NONCE = r"[0-9a-f]{32}"


def door_key(h, m, raw, me, sid, rid, v, bk, bid):
    options = [] if v.get("consent") else own_keys.teams(me)
    saved = v.get("saved")
    scope = rid + ":settings:" + str(saved["version"]) + ":" + v["hash"] if saved else rid
    def again(why="", chosen="me"): return form(h, v, options, fresh(sid, scope), why, chosen)
    if m == "GET": return again()
    try: f = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), max_num_fields=10)
    except ValueError: f = {}
    if not spend(sid, scope, round_trip.first(f, "nonce"), round_trip.first(f, "token")):
        return again("This form changed or expired. Review the current settings and try again.")
    key, who, seen = round_trip.first(f, "key") or "", round_trip.first(f, "who") or "me", round_trip.first(f, "hash") or ""
    if who != "me" and who not in dict(options): return again("You're no longer in that team. Choose again.")
    limits = None
    notes = bool(v.get("consent")) and round_trip.first(f, "enable") == "yes"
    web = bool((v.get("consent") or {}).get("web")) and round_trip.first(f, "web") == "yes"
    chat = bool((v.get("consent") or {}).get("chat")) and round_trip.first(f, "chat") == "yes"
    purpose = _purpose(notes, web, chat)
    if "chat_tools" in f:
        if (not chat or not (v.get("consent") or {}).get("chat_tools")
                or f["chat_tools"] != ["yes"] or f["chat"] != ["yes"]):
            return again("To share Brain tool results, select both chat and Brain tools.")
        purpose += "_tools"
    if purpose:
        try: limits = {k: int(round_trip.first(f, k) or "") for k in ("unit", "month")}
        except ValueError: return again("Enter limits in whole US cents.")
        if not spending_ok(limits):
            return again("Choose a positive per-run limit within a monthly limit of at most %d cents." % MONTH_CENTS_MAX)
    if saved:
        if (key or who != "me" or seen != v["hash"] or round_trip.first(f, "version") != str(saved["version"])
                or any(len(values) != 1 for values in f.values())):
            return again("This form changed. Review the current settings.")
        st, answer = bk("/api/own/%s/connect" % rid, {"settings_version": saved["version"], "hash": seen,
                                                     "purpose": purpose, "limits": limits})
        if st != 200 or not isinstance(answer, dict) or answer.get("status") != "updated":
            return connect_page.doc(h, "Check settings", "<p>Could not confirm the change.</p><a href='%s'>Reload settings</a>" % connect_page.E(own_keys.PREFIX + rid), 409)
        return connect_page.doc(h, "Settings saved", "<p>%s. Your key is unchanged.</p><a href='%s'>View settings</a>" % (_uses(purpose), connect_page.E(own_keys.PREFIX + rid)))
    return door_save(h, again, me, rid, bk, bid, options, key, who, seen, limits, purpose)


def door_save(h, again, me, rid, bk, bid, options, key, who, sn, limits=None, purpose="live_notes"):
    """write the key through the broker, then the team link"""
    had = broker_sight.sees(me, bid, rid)               # connected before: its see stays whatever this try does
    try:
        if not had: broker_sight.give(me, bid, rid)
    except errors.Fail: return again("We couldn't save your choice. Nothing was saved. Try again.", who)
    st, r = bk("/api/own/%s/connect" % rid, {"key": key, "group": None if who == "me" else who, "group_name": dict(options).get(who), "hash": sn, **({"limits": limits, **({"purpose": purpose} if purpose != "live_notes" else {})} if limits else {})})
    key = None
    if st != 200 or not isinstance(r, dict) or r.get("status") != "connected":
        kept = broker_sight.after_failure(me, bid, rid, had)   # nothing this post added stays
        if st == 404: return own_keys.gone(h)
        if st != 200 or not isinstance(r, dict): return again("We couldn't try the key. Nothing was saved. Try again." + kept, who)
        return again(str(r.get("why", "")) + " Nothing was saved." + kept, who)
    broker_sight.keep(me, bid, rid)
    title = r["title"] if isinstance(r.get("title"), str) else "It"   # the broker's word; the key is saved either way
    if limits:
        return connect_page.doc(h, "Key saved", "<p>%s enabled. Limits are %d cents per run and %d cents per month. Nothing started.</p>" % (_uses(purpose), limits["unit"], limits["month"]))
    if who != "me":
        try: batch.write(me, [{"op": "link", "src": who, "dst": rid, "kind": "see"}])
        except errors.Fail: return connect_page.doc(h, title + " is connected", "<p>It works, for you only: we couldn't share it with that team. Ask Claude to try again.</p>")
    return connect_page.doc(h, title + " is connected", "<p>We tried the key and it works. Go back to Claude and say it's done.</p>" + (
        "" if r.get("checked") else "<p class=soft>We couldn't check what else this key can do. We only send it read requests.</p>"))


def team_choice(options, chosen):
    """the radio of who may use what is connected: only me, or one of the person's teams (pages escape every name)"""
    return "".join("<label><input type=radio name=who value='%s'%s>%s</label>" % (connect_page.E(i), " checked" if i == chosen else "", connect_page.E(n))
                   for i, n in [("me", "Only me")] + [(g, n if n.lower().startswith("my team") else "My team: " + n) for g, n in options])


def token(sid, rid, nonce):
    """bound to this sign-in session, this record and one nonce: only this site's page for this person carries it"""
    return hmac.new(connections_calls.CFG["k_token"], ("own\0%s\0%s\0%s" % (sid, rid, nonce)).encode(), hashlib.sha256).hexdigest()


def fresh(sid, rid):
    n = secrets.token_hex(16)
    return n, token(sid, rid, n)


def spend(sid, rid, nonce, tok):
    """True once for a token this page gave this session for this record; never again"""
    if not (isinstance(nonce, str) and re.fullmatch(NONCE, nonce) and isinstance(tok, str)
            and hmac.compare_digest(tok.encode(), token(sid, rid, nonce).encode())): return False
    return not connections_calls.used_before("key form", nonce, 3600)


# The uses a person may consent to, by the name the broker keeps for each combination; also read to draw the saved settings.


PURPOSES = {
    "live_notes": ("live_notes",), "web": ("web",), "both": ("live_notes", "web"),
    "chat": ("chat",), "chat_notes": ("chat", "live_notes"), "chat_web": ("chat", "web"),
    "chat_both": ("chat", "live_notes", "web"),
}
PURPOSES.update({name + "_tools": uses + ("chat_tools",) for name, uses in PURPOSES.items() if "chat" in uses})


def form(h, v, options, ticket, why="", chosen="me"):
    """the page: everything on it is the broker's view of the record, the host shown the one the key will go to"""
    consent = v.get("consent")
    saved = v.get("saved") or {}
    limits_html = ""
    if consent:
        purpose = saved.get("purpose")
        limits = saved.get("limits", {})
        limits_html = "<fieldset><legend>Personal spending</legend>"
        for name, use, label in (("enable", "live_notes", consent["label"]), ("web", "web", consent.get("web")), ("chat", "chat", consent.get("chat")),
                                 ("chat_tools", "chat_tools", consent.get("chat_tools") if consent.get("chat") else None)):
            if label:
                checked = " checked" if use in PURPOSES.get(purpose, ()) else ""
                limits_html += "<label><input type=checkbox name=%s value=yes%s> %s</label><br>" % (name, checked, connect_page.E(label))
        limits_html += ("<p>%s</p><label>Per run (¢) <input name=unit type=number min=1 value='%s'></label>"
                        "<label>Per month (¢, UTC) <input name=month type=number min=1 value='%s'></label></fieldset>") % (
                            connect_page.E(consent["detail"]), connect_page.E(str(limits.get("unit", ""))), connect_page.E(str(limits.get("month", ""))))
    if saved:
        status = saved.get("listener", "")
        return connect_page.doc(h, "Manage " + v["title"], (
            "<p>Your personal key is saved. Newly enabled uses apply to new jobs only.</p>"
            "<p role=status>%s</p><p role=alert>%s</p>"
            "<form method=post autocomplete=off><input type=hidden name=hash value='%s'>"
            "<input type=hidden name=nonce value='%s'><input type=hidden name=token value='%s'>"
            "<input type=hidden name=version value='%s'>%s<button type=submit>Save settings</button></form>"
            "<p><a href='?replace=1'>Replace key</a></p>") % (
                connect_page.E(status), connect_page.E(why), connect_page.E(v["hash"]), connect_page.E(ticket[0]), connect_page.E(ticket[1]), connect_page.E(str(saved["version"])), limits_html))
    reads = ", ".join(dict.fromkeys(c["reads"] for c in v["calls"]))
    pick = team_choice(options, chosen)
    address = v.get("address") or "https://" + v["host"]   # an internal gateway may be plain http on a port of its own
    calls = "".join("<li>GET %s%s%s<br>%s</li>" % (connect_page.E(address), connect_page.E(c["path"]), (" · " + connect_page.E(", ".join(c["args"]))) if c["args"] else "",
                                                   connect_page.E(c["reads"])) for c in v["calls"])
    unencrypted = ("<p class='why warn'>This address is inside this deployment's own network and uses plain http: your key and what it "
                   "reads travel there unencrypted.</p>") if address.startswith("http://") else ""
    if consent:
        calls += "<li>POST https://api.anthropic.com/v1/messages for the uses checked below</li>"
    sent = "<li>The key goes in %s</li>" % connect_page.E(v["key_in"]) + "".join("<li>%s: %s</li>" % (connect_page.E(n), connect_page.E(x)) for n, x in v["headers"].items())
    old = v.get("replaces")
    notice = "<p class=soft>We only send read requests. Claude sends this service what it asks for.</p>"
    sharing = ("<fieldset><legend>Who can use it</legend>%s"
               "<p class=soft>Your team can use it and see what it reads, never the key.</p></fieldset>") % pick
    return connect_page.doc(h, "Connect " + v["title"], (
        "%s%s<p>%s</p><dl><dt>It can</dt><dd>Read %s</dd><dt>Used only with</dt><dd>%s</dd></dl>"
        "%s"
        "<details><summary>What it calls</summary><ul>%s%s</ul></details>%s%s"
        "<form method=post autocomplete=off><input type=hidden name=hash value='%s'><input type=hidden name=nonce value='%s'>"
        "<input type=hidden name=token value='%s'><label class=name for=key>Key</label>"
        "<input id=key type=password name=key required maxlength=4096 autocomplete=off spellcheck=false autocapitalize=off>"
        "<p class=soft>%s</p>%s%s"
        "<p class=soft>No one can read the key back, not even you.</p><button type=submit>Connect</button></form>") % (
            "<p class='why warn'>%s</p>" % connect_page.E(v["warning"]) if v.get("warning") else "", unencrypted, connect_page.E(v["why"]), connect_page.E(reads),
            connect_page.E(v["host"] if address == "https://" + v["host"] else address), "" if consent else notice, calls, sent,
            "<p class='why warn'>This replaces the key you connected for %s before%s.</p>" % (
                connect_page.E(v["host"]), ", which %s could use" % connect_page.E(old["group_name"]) if old.get("group_name") else "") if old else "",
            "<p class=why role=alert>%s</p>" % connect_page.E(why) if why else "", connect_page.E(v["hash"]), connect_page.E(ticket[0]), connect_page.E(ticket[1]), connect_page.E(v["key_hint"]),
            "" if consent or v["checked"] else "<p class=soft>We can't check how much this key can do, so make one that only reads.</p>", limits_html if consent else sharing))


MONTH_CENTS_MAX = 100000   # the highest monthly spending a person may set, in US cents


def spending_ok(limits):
    """the person's spending limit {unit, month} in whole US cents: 1 <= per run <= per month <= MONTH_CENTS_MAX"""
    return (isinstance(limits, dict) and set(limits) == {"unit", "month"} and all(type(n) is int for n in limits.values())
            and 1 <= limits["unit"] <= limits["month"] <= MONTH_CENTS_MAX)


def _purpose(notes, web, chat):
    if chat:
        return "chat_both" if notes and web else "chat_web" if web else "chat_notes" if notes else "chat"
    return "both" if notes and web else "web" if web else "live_notes" if notes else None


def _uses(value):
    if value and value.endswith("_tools"): return _uses(value[:-6]) + " including Brain tool results"
    return {"web": "Web updates", "live_notes": "Live notes", "both": "Web updates and live notes",
            "chat": "Chat", "chat_web": "Chat and web updates", "chat_notes": "Chat and live notes",
            "chat_both": "Chat, web updates and live notes", None: "Model listing only"}[value]
