"""The person pressed "Connect". What the service needs is brought to the Broker, and only when it works is it connected.

pressed: signin's Pressed, `what` is {connection, sum, back}. proof, by how the service is opened:
  {}                                    it has a sign-in of its own; {where} when each company has its own address for it, {key} when it takes a key made there
  {key, group, use, for_all}            one's own key. use: {what_for, how_much} or None. for_all: True when a Keeper of the Brain lets it pay for everybody
                                        who has none. An empty key leaves the kept one in its place
  {client_id, client_secret, group}     one's own app
A key goes from here to the Broker in this one call: it is not kept, not logged and not said again.
"""

import re

from core.api.connections import grant as grants
from core.api.connections.broker import WAIT_OWN, ask_as, new_number, silent
from core.api.connections.broker_right import broker_may_not, broker_may_read, group_named, keep_connected, let_broker_try
from core.api.connections.connect import is_connected, leads_to, sign_in_first, start, to_service, waiting, where_of
from core.api.connections.described import connection_of
from core.api.connections.ending import finish_first
from core.api.connections.model import use_of, uses_in
from core.api.nodes import change_setting
from core.api.nodes.settings import set_setting, value_of
from core.api.request.refusal import Refusal
from core.api.signin.host import form_of, one

CLIENT = re.compile(r"[A-Za-z0-9._@:-]{1,256}")
NOT_NOW = "It could not be tried now. Nothing was kept. Try again in a minute."
NOT_THIS_KEY = {"key_refused": "The service does not know this key.",
                "key_too_wide": "This is an administrator's key: it opens more than an account of your own. Make one in another account, that is no administrator's."}


def prove(caller, pressed, proof):
    """* I proved it is mine: I signed in there, or gave a key or an app of my own.

    -> {state: "on"}, or {state: "waiting", go_to, keep} when the person goes on to the service. The press counts once, in the same write as what it gives."""
    connection, back = pressed.what["connection"], pressed.what.get("back")
    shown = start(caller, connection)
    if shown["sum"] != pressed.what["sum"]: raise Refusal(409, "changed", "This changed since the page was opened. Look at it again.")
    found = connection_of(caller, connection)

    def once(base):
        if not base.execute("SELECT core_use_once(%s, %s) AS first", (pressed.once, pressed.until))[0].first:
            raise Refusal(409, "already_done", "This was pressed already.")

    if found.opens == "sign_in" and "key" in proof: return _instead_of_the_sign_in(caller, pressed, found, shown, proof["key"], once)
    if found.opens == "sign_in":
        where = where_of(proof.get("where"))
        grant = grants.give(caller, connection, shown["until"], once)
        return {"state": "on"} if grant["state"] == "active" else to_service(caller, found, grant, back=back, where=where)
    send = _with_key(caller, shown["own"], proof) if found.opens == "key" else _with_app(caller, shown["own"], proof)
    if send.get("for_all"): _look_who_pays(caller, value=connection)
    if _gives_more(shown["own"], send, proof.get("use")): sign_in_first(caller)
    done = _try(caller, found, send, once, shown["own"].get("authorize_base"), back)
    if shown["own"].get("consent"): _pays_for_all(caller, found.id, "for_all" in send)
    return done


def _instead_of_the_sign_in(caller, pressed, found, shown, key, once):
    """A key the person made at the service. The Broker asks the service whose it is, and only then is there a key behind this Grant."""
    if not shown["key_says"]: raise Refusal(400, "invalid", "This Connection takes no key of your own.")
    key = _a_key(key)
    sign_in_first(caller)
    if is_connected(caller, found.id): raise Refusal(409, "refused", "It is connected already. Disconnect it first.")
    finish_first(caller.account, found.id)
    grant = grants.give(caller, found.id, shown["until"], once)
    status, answer = ask_as(caller.account, "/api/broker-grants/%s/key" % grant["id"], {"key": key}, new_number(), seconds=WAIT_OWN)
    if status == 200 and answer.get("status") == "connected": return {"state": "on"}
    if status == 409: raise Refusal(409, "refused", "Nothing was kept. %s" % NOT_THIS_KEY.get(answer.get("reason"), "It cannot be connected here yet."))
    raise silent(NOT_NOW)


def _pays_for_all(caller, connection, yes):
    """Which key pays for whoever has none is a Setting: this one from now on, or no longer this one."""
    if yes: set_setting(caller, "paying_key", connection)
    elif value_of("paying_key") == connection:
        try: _look_who_pays(caller, take_back=True)
        except Refusal as no:
            if no.status not in (403, 404): raise
        else: set_setting(caller, "paying_key", take_back=True)


def _look_who_pays(caller, **change):
    """Refuses whoever may not set it so, before the key goes to the Broker. Who may, the database says; not_found: they do not even see where it stands."""
    change_setting.look(caller, {"key": "paying_key", "at": "all", **change})


def _gives_more(own, send, use) -> bool:
    """What a stolen login could do for good, so they sign in again first (core_sign_in_first in core/sql/access/passes.sql): a new key or app,
    another Group, one more use, a higher limit, or that it pays for all. To go on with what is there, or with less, one press is enough."""
    if send.get("key") != "" or "for_all" in send and not (own.get("saved") or {}).get("for_all"): return True
    now, limits = uses_in(own), send.get("limits") or {}
    return send["group"] not in (None, own["kept"]["group"]) or bool(limits) and (
        not set(use["what_for"]) <= set(now["what_for"]) or any(cents > (now["how_much"] or {}).get(name, 0) for name, cents in limits.items()))


def proof_in(request):
    """* The fields of the form of connect.page, as a proof."""
    fields = form_of(request)
    if "client_id" in fields:
        return {"client_id": one(fields, "client_id"), "client_secret": one(fields, "client_secret"), "group": one(fields, "group") or None}
    if "key" not in fields: return {"where": one(fields, "where") or ""} if "where" in fields else {}
    money = {name: int(value) for name in ("unit", "month") if (value := one(fields, name) or "").isascii() and value.isdigit() and len(value) < 10}
    return {"key": one(fields, "key"), "group": one(fields, "group") or None,
            "use": {"what_for": fields["what_for"], "how_much": money} if "what_for" in fields else None, "for_all": "for_all" in fields}


def _with_key(caller, own, proof):
    """What the Broker takes with a key."""
    key, group, use = proof.get("key"), proof.get("group") or None, proof.get("use")
    if key != "" or not own.get("kept"): key = _a_key(key)      # else the one that is kept stays
    if own.get("consent") and group: raise Refusal(409, "personal", "A key that pays for a model is its owner's alone.")
    send = {"key": key, "group": group, "group_name": group_named(caller.account, group), "hash": own["hash"], **({"for_all": True} if proof.get("for_all") else {})}
    if not use and "for_all" not in send: return send
    if not own.get("consent"): raise Refusal(400, "invalid", "This key is not for a model.")
    if not use: return send
    purpose, limits = use_of(own, use.get("what_for"), use.get("how_much"))
    return {**send, "purpose": purpose, "limits": limits} if purpose else send


def _a_key(key):
    key = key.strip() if isinstance(key, str) else ""           # one copied from a page often brings a space or an end of line along
    if not 8 <= len(key) <= 4096 or not key.isprintable(): raise Refusal(400, "invalid", "This is not a key.")
    return key


def _with_app(caller, own, proof):
    name, secret, group = proof.get("client_id"), proof.get("client_secret") or "", proof.get("group") or None
    if not isinstance(name, str) or not CLIENT.fullmatch(name): raise Refusal(400, "invalid", "This is not a client ID.")
    if not isinstance(secret, str) or len(secret) > 512 or not (secret or own.get("client")): raise Refusal(400, "invalid", "The client secret is missing.")
    return {"client_id": name, "client_secret": secret, "group": group, "group_name": group_named(caller.account, group), "hash": own["hash"]}


def _try(caller, found, send, once, sends_to, back):
    """The Broker tries it with the service. It may read this Connection for as long as the try takes, and for good only when it worked; when it did not,
    nothing stays of it. A Connection that was connected before stays as it was. sends_to: where one's own app sends the person."""
    finish_first(caller.account, found.id)
    had, word = broker_may_read(caller, found.id), new_number()
    let_broker_try(caller, found.id, once)
    done = {}
    try:
        status, answer = ask_as(caller.account, "/api/own/%s/connect" % found.id, send, word, seconds=WAIT_OWN)
        if status >= 500: raise silent(NOT_NOW)
        if status != 200 or answer.get("status") not in ("connected", "authorize"):
            raise Refusal(409, "refused", "Nothing was kept. %s" % str(answer.get("why") or "It was not taken.")[:300])
        if answer["status"] == "authorize" and not leads_to(answer.get("authorize_url"), sends_to):
            raise Refusal(409, "refused", "The way to the service is not the one this Connection names.")
        done = answer
    finally:
        if not done: broker_may_not(caller, found.id, only_tried=had)       # also when no answer came: a key it did take is then dropped by the Broker
    if done["status"] == "authorize": return waiting(caller, found.id, done["authorize_url"], word, group=send["group"], had=had, back=back)
    keep_connected(caller, found, send["group"])
    return {"state": "on"}
