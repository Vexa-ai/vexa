"""Connecting a service: what the person is shown, the way to the service, and the way back.

One road for all. The page says what will be read and until when; the person presses (prove.py); a service that has a sign-in of its own asks them there,
and they come back here. What each step needs of the one before is sealed for this browser alone.
It is one file, longer than most: what one step seals the next one opens, and whoever changes the one reads the other.
"""

import json
import re
import urllib.parse
from datetime import datetime
from html import escape as E

from core.api.connections import grant as grants
from core.api.connections.broker import SIGNED_IN, WAIT, WAIT_OWN, ask_as, in_seconds, new_number, silent
from core.api.connections.broker_right import broker_may_not, broker_may_read, groups_to_share_with, keep_connected, shown_as_shared
from core.api.connections.described import by_name, connection_of, days_of, declared_for, first_declared, short
from core.api.connections.ending import finish_first, said_yes
from core.api.connections.model import USES, stands_still, uses_in, view_of
from core.api.connections.why_not import SAYS, page_after, page_of, silent_there, why_not
from core.api.keys.encrypted import decrypt, encrypt
from core.api.nodes.settings import value_of
from core.api.nodes.whoami import who_am_i
from core.api.request import fault
from core.api.request.outside import outside
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.signin import host as hosts
from core.api.signin import look
from core.api.signin.pressed import form_field

DOOR = "connect"                                            # whoever takes the press asks for a page of exactly this door
IDENTITY = {"openid", "email", "profile"}                   # who somebody is, and nothing else
STATE = re.compile(r"vx[co]_[A-Za-z0-9_-]{8,200}")          # by it an answer is known as ours: vxc_ a sign-in, vxo_ one's own app
ACCOUNT_THERE = re.compile(r"[A-Za-z0-9_-]{1,80}")
WHERE = re.compile(r"[a-z0-9][a-z0-9.-]{1,251}[a-z0-9]")    # an address without its https://. Which ones are the service's own the Broker knows
AGAIN = "<p class=quiet><a href='%s'>Sign in again</a> first %s.</p>"
OR_KEY = ("<h2>Or with a key of yours</h2><form method=post autocomplete=off>%s"
          "<label>Key <input type=password name=key required maxlength=4096 autocomplete=off spellcheck=false></label>"
          "<p class=quiet>%s No one can read it back, not even you.</p><p class='do or'><button>Connect with this key</button></p></form>")
AFTER_SIGN_IN = 5                                           # seconds for each question to the Broker: somebody new is on their way in, and does not wait long


# ---- what the person is shown

def start(caller, connection):
    """* What the Brain will get, from whom, until when. Nothing is written by looking. `sum` binds the yes to exactly this. `own`: what the Broker says of
    one's own Connection, None for the others."""
    found = connection_of(caller, connection)
    shown = _own_shown(caller, found) if found.own else _shown(found)
    return {**shown, "until": _until(shown["days"]) if shown["days"] else None, "sum": short(found.id, json.dumps([found.body, shown], sort_keys=True))}


def page(host, login, caller, connection, back=None, why=None):
    """* The same as a page, at /connect/{id}. It needs no script. `back`: where one goes on to once it is connected. Only a page of ours
    counts; another address is passed over, as if none was given. `why`: it was tried just now, and why it is not connected: a word of why_not.SAYS."""
    shown = start(caller, connection)
    own = shown["own"]
    if own and not (own.get("kept") or own.get("client")): sign_in_first(caller)        # before a key is typed, and not once it is
    grant = None if own else grants.grant_of(caller, caller.account, connection)
    done = broker_may_read(caller, connection) if own else _is_on(grant)
    gets = [*dict.fromkeys(shown["gets"]), *(["what happens there, as it happens"] if shown["events"] else [])]
    rows = [("From", shown["host"])]
    if shown["until"]: rows.append(("If connected again, until" if done else "Until", _day(shown["until"])))
    if own:
        rows += [("Why", own["why"]), *(("It asks", " ".join([call["path"], *call["args"]])) for call in own["calls"])]
        if own.get("key_in"): rows.append(("The key goes", own["key_in"]))
        if own.get("redirect_uri"): rows.append(("Address to set in your app", own["redirect_uri"]))
    fields = {"sign_in": lambda: _where_field(shown), "key": lambda: _key_fields(caller, own, who_am_i(caller)["keeps_all"]), "app": lambda: _app_fields(caller, own)}[shown["opens"]]()
    what = {"connection": connection, "sum": shown["sum"], "back": back if hosts.own_path(back) else None}
    sealed = form_field(host, login, DOOR, what, int(outside().clock()) + value_of("connect_minutes") * 60)
    return look.page(("%s is connected" if done else "Connect %s") % shown["title"], "".join([
        *("<p class=no role=alert>%s</p>" % E(SAYS[word]) for word in SAYS if word == why), *("<p>%s</p>" % E(said) for said in _how_it_stands(own, grant if done else None)),
        *("<p><b>%s</b></p>" % E(warning) for warning in _warnings(own)),
        "<h2>Vexa gets</h2><ul>", *("<li>%s</li>" % E(one[:1].upper() + one[1:]) for one in gets), "</ul>", "<p>Vexa only reads there. It changes nothing.</p>" if shown["only_reads"] else "", look.rows(rows),
        "<p class=quiet>You can disconnect at any time.</p><form method=post autocomplete=off>", sealed, fields, _presses(own, done, what["back"]), "</form>",
        _or_key(caller, connection, shown, sealed, what["back"])]),
        leads_on=shown["opens"] != "key", service=shown["title"])


def _or_key(caller, connection, shown, sealed, back):
    """Under the button: a key in place of the sign-in there. Whoever has to sign in again before they give one, or give more, is told so here."""
    first = lambda what_for: AGAIN % (E(page_of(connection, back, again=1)), what_for)
    if shown["own"]: return "" if caller.fresh else first("to give another key or app, or to let one do more")
    if not shown.get("key_says") or is_connected(caller, connection): return ""
    return OR_KEY % (sealed, E(shown["key_says"])) if caller.fresh else first("to connect with a key of yours")


def _presses(own, done, back):
    """Nobody has to connect anything, and whoever is connected goes on: then that is the first of the two, but where there is something to fill in."""
    press, leave = "<button class=go>%s</button>" % _button(own, done), "<a href='%s'>%s</a>" % (E(back or "/"), "Go on" if done and not (own and stands_still(own)) else "Not now")
    return "<p class=do>%s</p>" % (leave + press if done and not own else press + leave)


def sign_in_first(caller):
    """Before the Brain gets a key of theirs, or may do more with one. Whether they must sign in again for it, the database says, and refuses."""
    with as_caller(caller) as base: base.execute("SELECT core_sign_in_first('put_key')")


def is_connected(caller, connection) -> bool:
    """A Connection that a Package brought: the Broker has a key of this person for it."""
    return _is_on(grants.grant_of(caller, caller.account, connection))


def _is_on(grant): return bool(grant) and grant["state"] == "active"


def _shown(found):
    declared = declared_for(found.name)
    if not declared: raise Refusal(409, "refused", "Nothing here works with this Connection yet.")
    return {"title": found.title, "host": "your company's own address at %s" % found.title if found.each_its_own else found.host, "opens": found.opens, "gets": list(declared.gets), "events": bool(found.body.get("hook")),
            "days": days_of(found, declared), "only_reads": _only_reads(found), "own": None,
            "asks_where": urllib.parse.urlsplit(found.signs_in_at).hostname if found.each_its_own and found.signs_in_at else None,
            "key_says": ((found.body.get("sign_in") or {}).get("own_key") or {}).get("says")}


def _own_shown(caller, found):
    with as_caller(caller) as base: base.execute("SELECT core_must('decide', %s)", (found.id,))
    seen = view_of(caller.account, found)
    return {"title": seen.get("title") or found.title, "host": seen.get("address") or seen["host"], "opens": found.opens,
            "gets": [call["reads"] for call in seen["calls"]], "events": False, "days": None, "only_reads": False, "own": seen}


def _until(days): return in_seconds(days * 86400)


def _only_reads(found):
    """The service itself lets nothing else be done by this sign-in: each thing that is asked of it there ends in `.readonly`."""
    scopes = ((found.body.get("credential") or {}).get("oauth2") or {}).get("scopes")
    return bool(scopes) and all(str(scope).endswith(".readonly") for scope in scopes)


def _day(until): return look.day(datetime.fromisoformat(until))


def _how_it_stands(own, grant):
    if own and stands_still(own): return ["Its terms are new, and it waits for your yes. Your key is kept."]
    return ["Until %s. To use another account, disconnect this one first." % _day(grant["until"])] if grant else []


def _button(own, done):
    if own and stands_still(own): return "Go on with these terms"
    return "Save" if own and own.get("kept") and not own.get("client") else "Connect again" if done else "Connect"


def _warnings(own):
    if not own: return []
    given = [own["warning"]] if own.get("warning") else []
    if str(own.get("address")).startswith("http://"): given.append("This address uses plain http: your key and what it reads travel there unencrypted.")
    if own.get("replaces"): given.append("This takes the place of the key you connected for %s before." % own["host"])
    if own.get("checked") is False and not own.get("consent"): given.append("What else this key can do cannot be checked, so make one that only reads.")
    return given


def _where_field(shown):
    if not shown.get("asks_where"): return ""
    return ("<label>Where you sign in <input name=where maxlength=253 autocomplete=off autocapitalize=none spellcheck=false placeholder='%s'></label>"
            "<p class=quiet>Leave it empty if you sign in at %s. Else write your company's own address, as you see it in your browser there.</p>" % ((E(shown["asks_where"]),) * 2))


def where_of(said) -> str:
    """The address a person wrote or copied from their browser, without what stands around it."""
    said = said.strip().lower() if isinstance(said, str) else ""
    where = said.removeprefix("https://").split("/")[0]
    if where and not WHERE.fullmatch(where): raise Refusal(400, "invalid", "This is not an address.")
    return where


def _key_fields(caller, own, keeps_all):
    """The key goes from this form to the Broker. It is kept, logged and shown nowhere here."""
    kept = own.get("kept")
    key = ("<label>Key <input type=password name=key%s maxlength=4096 autocomplete=off spellcheck=false></label>"
           "<p class=quiet>%s No one can read it back, not even you.</p>"
           % ("" if kept else " required", "Your key is kept. Leave this empty, or give another in its place." if kept else E(own["key_hint"])))
    if not own.get("consent"): return key + _group_fields(caller, own["id"])
    consent, now = own["consent"], uses_in(own)
    offered = [(use, consent.get("label" if use == "live_notes" else use)) for use in USES]
    boxes = "".join("<label><input type=checkbox name=what_for value=%s%s> %s</label>" % (use, " checked" if use in now["what_for"] else "", E(text))
                    for use, text in offered if text)
    limits = now["how_much"] or {}
    money = "".join("<label>%s, in US cents <input type=number min=1 name=%s value='%s'></label>" % (text, name, E(str(limits.get(name, ""))))
                    for name, text in (("unit", "At most for one job"), ("month", "At most a month")))
    most = "".join("<li>%s: %d¢. %s</li>" % (E(model["name"]), consent["web_most"][model["id"]], E(model["says"])) for model in value_of("models")
                   if model["id"] in consent["web_most"])
    all_ = ("<label><input type=checkbox name=for_all value=yes%s> %s</label>" % (" checked" if (own.get("saved") or {}).get("for_all") else "", E(consent["for_all"]))
            if keeps_all else "")
    return "%s<h2>What it may be used for</h2>%s<p class=quiet>%s</p><p>What a web update reserves at the most:</p><ul>%s</ul>%s%s" % (key, boxes, E(consent["detail"]), most, money, all_)


def _app_fields(caller, own):
    kept = own.get("client") or {}
    secret = "A secret is kept already. Leave this empty to keep it." if kept else "No one can read it back, not even you."
    return ("<label>Client ID <input name=client_id required maxlength=256 value='%s' autocomplete=off></label>"
            "<label>Client secret <input type=password name=client_secret maxlength=512 autocomplete=off></label><p class=quiet>%s</p>%s"
            % (E(kept.get("client_id", "")), secret, _group_fields(caller, own["id"])))


def _group_fields(caller, connection):
    now, others = shown_as_shared(caller, connection)
    choices = [("", "Nobody else" if others else "Only me"), *groups_to_share_with(caller.account)]
    stays = "<p>It is shared with %s too. What you save here does not change that.</p>" % E(", ".join(others)) if others else ""
    return "<h2>Who can use it</h2><p class=quiet>A Group sees what it reads, never the key.</p>" + stays + "".join(
        "<label><input type=radio name=group value='%s'%s> %s</label>" % (E(id), " checked" if id == (now or "") else "", E(name)) for id, name in choices)


# ---- the way to the service

def to_service(caller, found, grant, seconds=WAIT, back=None, where=""):
    """Where the person goes on to, for a Grant that waits. -> {state: "waiting", go_to, keep}
    where: the address at which they sign in, where each company has its own. "": the one the Connection says.

    Some services have an account at the Broker, apart from the Grant. Its label is the name of the Connection: by it an end knows whose it is."""
    if not found.signs_in_at: raise Refusal(409, "refused", "This Connection does not say where a person signs in.")
    where = where if found.each_its_own else ""
    finish_first(caller.account, found.id)
    word, provider, account_there = new_number(), (found.body.get("credential") or {}).get("provider"), None
    if provider:
        answer = _begun(found, ask_as(caller.account, "/api/setup", {"provider": provider, "label": found.name}, word, seconds=seconds))
        account_there = answer.get("connection_id")
        if not isinstance(account_there, str) or not ACCOUNT_THERE.fullmatch(account_there): raise silent()
        answer = _begun(found, ask_as(caller.account, "/api/connections/%s/authorize" % account_there, {"where": where} if where else {}, word, seconds=seconds))
    else: answer = _begun(found, ask_as(caller.account, "/api/broker-grants/%s/authorize" % grant["id"], {}, word, seconds=seconds))
    go_to = answer.get("authorize_url")
    sent_to = urllib.parse.urlsplit(found.signs_in_at)._replace(**({"netloc": where} if where else {})).geturl()
    if not leads_to(go_to, sent_to) or not _asks_the_person(go_to):
        raise Refusal(409, "refused", "The way to the service is not one that asks you there.")
    return waiting(caller, found.id, go_to, word, grant=grant["id"], account_there=account_there, back=back)


def waiting(caller, connection, go_to, word, **kept):
    """`keep` goes into a cookie of this browser. It says who left, for what, and which answer is theirs."""
    seconds = value_of("connect_minutes") * 60
    left = {"connection": connection, "account": caller.account, "state": short(_state_in(go_to)), "word": word, "until": in_seconds(seconds), **kept}
    return {"state": "waiting", "go_to": go_to, "keep": encrypt(left, outside().keys.encrypting.of("connect"), int(outside().clock()) + seconds)}


def leads_to(go_to, address) -> bool:
    """To the service itself and nowhere else, and with a word by which its answer is known."""
    return isinstance(go_to, str) and isinstance(address, str) and address.startswith("https://") and go_to.startswith(address + "?") and bool(_state_in(go_to))


def _state_in(address):
    """The word the service will bring back, or None."""
    found = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).get("state") or []
    return found[0] if len(found) == 1 and STATE.fullmatch(found[0]) else None


def _asks_the_person(go_to):
    """By a screen of the service's own. It may be left out only when the service is to say no more than who they are."""
    return bool({"consent", "select_account"} & set(_asked(go_to, "prompt"))) or _only_who(go_to)


def _only_who(go_to):
    scopes = _asked(go_to, "scope")
    return bool(scopes) and set(scopes) <= IDENTITY and _asked(go_to, "access_type") in ([], ["online"])


def _asked(go_to, name): return " ".join(urllib.parse.parse_qs(urllib.parse.urlsplit(go_to).query).get(name) or []).split()


def _begun(found, answered):
    status, answer = answered
    if status == 200: return answer
    if status == 400: raise Refusal(400, "invalid", "People do not sign in to %s at this address." % found.title)
    # It has no app at the service, or was started so lately that it does not know this Connection yet
    if status == 409: raise Refusal(409, "refused", "%s cannot be connected here yet: this Brain has no app of its own at %s. Whoever runs the Brain sets one up. Was that"
                                                    " done just now? Then try again in a minute." % (found.title, urllib.parse.urlsplit(found.signs_in_at).hostname))
    raise silent()


# ---- the way back

def came_back(caller, answer):
    """* The person came back from the service. answer: {state, code, error, keep}. None: this is not ours but an answer to a sign-in.

    Always the same person, still signed in, in the same browser. A browser sends no login along when another site sends it here; the address that is called
    opens itself once more then, and only after that asks this."""
    state = answer.get("state")
    if not isinstance(state, str) or not STATE.fullmatch(state): return None
    left = decrypt(answer.get("keep"), outside().keys.encrypting.of("connect"))
    if not left or left["state"] != short(state) or left["account"] != caller.account: raise _start_again()
    with as_caller(caller) as base:
        if not base.execute("SELECT core_use_once(%s, %s) AS first", (short("connect", state), left["until"]))[0].first: raise _start_again()
    brought = {"state": state, **{name: answer[name] for name in ("code", "error") if isinstance(answer.get(name), str) and len(answer[name]) <= 2048}}
    try: why = _app_came_back(caller, left, brought) if state.startswith("vxo_") else _sign_in_came_back(left, brought)
    except Refusal as no:
        if no.status != 503: raise
        why = silent_there(no)          # the answer counts once and is used up: to load this address again would not help, to press again does
    return {"connection": left["connection"], "state": "refused" if why else "on", "next": page_after(left["connection"], left.get("back"), why)}


def _sign_in_came_back(left, brought):
    """None: it is connected. Else the word why not. The Broker takes the code to the service itself. For an account it keeps apart from the Grant, it is
    then told that this Grant may use it."""
    status, done = ask_as(left["account"], SIGNED_IN + "?" + urllib.parse.urlencode(brought), session=left["word"])
    if status != 200 or done.get("status") != "connected": return why_not(brought, status, done)
    if not left["account_there"]: return None
    return _account_for_grant(left) if done.get("connection_id") == left["account_there"] else why_not({}, status, {"reason": "another_connection"})


def _account_for_grant(left):
    """The person has signed in already, and a code counts once: so this is asked twice before it counts as failed. An account that no Grant uses is ended."""
    address, why = "/api/connections/%s" % left["account_there"], None
    for _ in range(2):
        try: status, answer = ask_as(left["account"], address + "/grant", {"grant": left["grant"]}, left["word"])
        except Refusal as no:
            why = silent_there(no)
            continue
        if status == 200 and answer.get("state") == "active": return None
        why = why_not({}, status, answer)
    said_yes(left["account"], address + "/disconnect")          # when it is silent now too, it goes with the next end of this Connection
    return why


def _app_came_back(caller, left, brought):
    status, done = ask_as(left["account"], "/api/own/callback", brought, left["word"], seconds=WAIT_OWN)
    if status != 200 or done.get("status") != "connected" or done.get("rid") != left["connection"]:
        broker_may_not(caller, left["connection"], only_tried=left["had"])
        return why_not(brought, status, done)
    keep_connected(caller, connection_of(caller, left["connection"]), left["group"])
    return None


def _start_again(): return Refusal(403, "start_again", "This was begun in another browser, or too long ago. Begin again.")


# ---- somebody new

def first_one(caller, back):
    """* Somebody new connects at their first sign-in, if the service is to say only who they are: that needs no page. A sign-in never fails by this and
    is not held up for long: whoever is not asked now connects from the page. `back`: the page they signed in for, and go on to."""
    try:
        declared = first_declared()
        if not declared: return None
        found = by_name(caller, declared.connection)
        grant = grants.give(caller, found.id, _until(declared.days))
        if grant["state"] == "active": return None
        going = to_service(caller, found, grant, AFTER_SIGN_IN, back=back)
        return {"connection": found.id, "go_to": going["go_to"], "keep": going["keep"]} if _only_who(going["go_to"]) else None
    except Refusal as no:
        fault.say_fault("connections", no, None)
        return None
