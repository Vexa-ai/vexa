"""A model: how it is asked, and what the Broker holds of one's own key to one: for which uses it is given, and for how much money.

Whose key pays stands in the key of the job: the person's own, or the one of the Brain that pays for whoever has none.
"""

import json
import re
import urllib.error
import uuid
from datetime import datetime, timezone

from core.api.connections.broker import (LOST, WAIT_OWN, answer_in, as_it_goes_out, ask_as, ask_signed, connect_first, lines_of, new_number, not_taken, now,
                                         open_signed, silent, there_is_one, time_again)
from core.api.connections.described import connection_of, eyes_of, no_such
from core.api.nodes.settings import value_of
from core.api.request import fault
from core.api.request.forms import THE_WORKER, WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

LONGEST_QUESTION = 64 * 1024                    # bytes: what the Broker reads of a question
TOO_MUCH = "This is more than a model can be asked at once."
WAIT_MODEL, WAIT_SPENT = 130, 5                 # seconds: a question, what a key has spent

SEARCH = "public_web_search"
TOOLS = {"notes": set(), "chat": {"brain_mcp"}, "task": {"brain_mcp", "public_web_search"}}     # as in shared/contracts/broker/inference.schema.json#tool_call/properties/name/enum. The use that stands in the key of the job -> what it may give a model
NO = {"inference_disabled": "The person has not agreed to this use.", "old_job": "This was asked before the person agreed to it.",
      "changed": "The person changed what they agreed to.", "budget_exceeded": "The limit of money the person set is reached.",
      "usage_limit": "The limit of questions is reached.", "duplicate_request": "This question was asked already, and is not paid twice.",
      "bad_model": "This model is no longer offered. Choose another.",
      "full_today": "What the Brain spends in a day on this is spent. It goes on tomorrow."}


def ask_model(caller, key, messages, tools, number, tell=None, choose=False):
    """* Asks a model for one job, with the person's own key or with the one of the Brain that pays for whoever has none. The program of the agent is served by this, at /v1/model.

    key: the Token of the job. By which Connection, which model, for which consent and which use stands in it, and never comes from the request.
    What that model costs and how long it may answer the Setting `models` says, and the Broker counts by it.
    choose: it only chooses among given answers. How much it thinks for that says the Setting `decisions_think`, and not the one of the model.
    number: 32 signs, one for each question. tell(text): hears the whole text so far, as it grows.
    While it is asked, the job counts among those at work: core_ask_model. What the answer cost is added up with the job, also when the job was taken back meanwhile;
    the answer itself is then given to nobody."""
    model = key.model if key.kind == "job" else None
    if not model or model.get("use") not in TOOLS: raise Refusal(403, "not_allowed", "This key asks no model.")
    call, inputs = _question(key, model, messages, tools, number, choose)
    if not _begin(caller, key.session): raise Refusal(503, "busy", "As many are at work as may be. Ask again in a moment.")
    cost = 0
    try:
        said = {"v": 1, "own": "inference", "as": key.account, "sent_at": now(), "nonce": number,
                "record": model["connection"], "call": call, "args": inputs, **({"for_all": model["for_all"]} if "for_all" in model else {})}
        if "for_all" in model and value_of("paying_key") != model["connection"]: raise _nobody_pays()
        if len(as_it_goes_out(said)) > LONGEST_QUESTION: raise Refusal(413, "too_big", TOO_MUCH)
        answer = _answer_of(*(_read_growing(said, tell) if inputs.get("stream") else ask_signed("/own", said, WAIT_MODEL)), "for_all" in model)
        cost = (answer.get("usage") or {}).get("micro_usd", 0)
        return answer
    finally:
        if cost: _add_cost(key.job, cost)       # first: whether the job is still at it does not change what was paid
        _begin(caller, key.session, answered=True)


def spent(connection) -> dict | None:
    """* How the key stands that pays for everybody who has none: {provider, today, month, full_until}, the sums in millionths of a dollar. {}: this key does not.
    None: nobody can say now. The Broker is silent, which it may be for five seconds, or did not take the question."""
    if not there_is_one(): return {}
    said = {"v": 1, "own": "inference", "as": WORKER, "sent_at": now(), "nonce": new_number(), "record": connection, "call": "spent", "args": {}}
    try: status, answer = ask_signed("/own", said, WAIT_SPENT)
    except Refusal: return None
    if status == 200 and answer.get("status") == "ok": return answer["answer"]
    fault.say_no("paying key", status, answer.get("reason"))
    return {} if status in (404, 409) else None         # only these two speak of the key. Too many questions, or one of a wrong form, say nothing of it


def _add_cost(job, cost):
    """As the Brain: a key whose job is over writes nothing more. When it cannot be written the answer is given all the same, for it is paid; the log says it."""
    try:
        with as_caller(THE_WORKER) as base: base.execute("SELECT core_add_cost(%s, %s)", (job, cost))
    except Exception as error: fault.say_fault("cost of a model", error, None)
    time_again()


def _begin(caller, session, answered=False):
    with as_caller(caller) as base: return base.execute("SELECT core_ask_model(%s, %s) AS free", (session, answered))[0].free


def asked_model(model):
    """One of the Setting `models`, as the Broker is told of it."""
    return {"name": model["id"], **{field: model[field] for field in ("window", "effort", "prices", "search")}}


def _question(key, model, messages, tools, number, choose):
    """In the Broker's words, within what it can do: the table on the page of this folder."""
    use, tools = model["use"], set(tools or ())
    good = isinstance(messages, list) and 1 <= len(messages) <= 64 and isinstance(number, str) and re.fullmatch(r"[0-9a-f]{32}", number)
    if not good: raise Refusal(400, "invalid", "messages or number is not in its form.")
    if not tools <= TOOLS[use]: raise Refusal(400, "invalid", "This key gives a model no such Tool.")
    offered = next((one for one in value_of("models") if one["id"] == model["name"]), None)
    if not offered: raise Refusal(409, "bad_model", NO["bad_model"])
    if choose: offered = {**offered, "effort": "low" if value_of("decisions_think") else "none"}
    asked = datetime.fromisoformat(model["asked_at"]).astimezone(timezone.utc)
    # The Broker counts turns and money by this id. Asked for again, the same Node is another job there, or each of its questions would be one asked already
    job = str(uuid.uuid5(uuid.UUID(key.job), asked.isoformat()))
    inputs = {"job": job, "created": int(asked.timestamp()), "model": asked_model(offered), "messages": messages,
              "max_tokens": offered["answer"]}
    if use == "notes": return "messages", inputs
    if tools == {SEARCH}: return "web_search", inputs       # nothing but a search: the Broker looks. Beside another Tool the model only asks for one
    if not tools: return "chat", {**inputs, "stream": True}
    inputs |= {"round": len(messages) // 2, "consent_revision": model["consent"], "stream": True}
    return "chat_tools", {**inputs, "task": True} if use == "task" else inputs


def _read_growing(said, tell):
    """An answer that comes in lines: the text so far, again and again, and at the end the whole of it."""
    last = {}
    try:
        with open_signed("/own", said, WAIT_MODEL) as lines:
            for line in lines_of(lines):
                last = json.loads(line)
                if tell and isinstance(last.get("draft"), str): tell(last["draft"])
    except urllib.error.HTTPError as no: return answer_in(no)
    except (*LOST, ValueError, AttributeError) as lost: raise silent() from lost
    finally: time_again()
    return 200, last


def _nobody_pays(): return Refusal(409, "no_payer", "The Brain does not pay for this any more. The job waits.")


def _answer_of(status, said, for_all):
    if said.get("status") == "ok" and isinstance(said.get("answer"), dict): return said["answer"]
    reason = said.get("reason")
    if status == 404: raise _nobody_pays() if for_all else connect_first()
    if for_all: said = {"reason": reason}        # the limits are the Brain's: there is nothing for the person to raise
    if reason in NO: raise Refusal(409, reason, NO[reason], **({"needs": said["needs"]} if "needs" in said else {}))      # to what the limit is to be raised
    if reason in ("provider_refused", "bad_model_response"): raise Refusal(503, reason, "The model did not answer as it should. Try again later.")
    if reason == "too_many": raise Refusal(429, "too_often", "Too many questions in one minute.")
    if status == 413: raise Refusal(413, "too_big", TOO_MUCH)
    if status == 400 or str(reason).startswith("bad_"): raise not_taken()
    raise silent()


# ---- one's own key to it

USES = ("live_notes", "web", "chat", "chat_tools")     # as in shared/contracts/api/api.schema.json#what_for/items/enum

# The Broker has one word for each set of uses.
WORDS = {frozenset(uses): word for word, uses in {
    "live_notes": ("live_notes",), "web": ("web",), "both": ("live_notes", "web"), "chat": ("chat",), "chat_notes": ("chat", "live_notes"),
    "chat_web": ("chat", "web"), "chat_both": ("chat", "live_notes", "web"), "chat_tools": ("chat", "chat_tools"),
    "chat_notes_tools": ("chat", "live_notes", "chat_tools"), "chat_web_tools": ("chat", "web", "chat_tools"),
    "chat_both_tools": ("chat", "live_notes", "web", "chat_tools")}.items()}


def view_of(account, found, seconds=WAIT_OWN) -> dict:
    """What the Broker would keep of this Connection, as its owner is shown it: {hash, calls, key_in, consent?, saved?, …}. The key is not in it."""
    status, seen = ask_as(account, "/api/own/%s/view" % found.id, {"body": found.body, "models": [asked_model(model) for model in value_of("models")]}, seconds=seconds)
    if status == 404: raise no_such()
    if status != 200: raise silent()
    if seen.get("status") != "ok": raise Refusal(409, "refused", "It cannot be connected as it is described: %s" % str(seen.get("why"))[:300])
    return seen


def use_of(seen, what_for, how_much):
    """-> (the Broker's word for these uses, the limits); (None, None) for none."""
    offered = {use for use in USES if seen["consent"].get("label" if use == "live_notes" else use)}
    if not isinstance(what_for, list) or not all(isinstance(use, str) for use in what_for) or not set(what_for) <= offered:
        raise _wrong("this key cannot be used for that")
    if not what_for: return None, None
    purpose = WORDS.get(frozenset(what_for))
    if not purpose: raise _wrong("chat_tools goes only together with chat")
    most = value_of("model_month_most_cents")
    good = isinstance(how_much, dict) and set(how_much) == {"unit", "month"} and all(type(cents) is int for cents in how_much.values())
    if not good or not 1 <= how_much["unit"] <= how_much["month"] <= most:
        raise _wrong("how_much is {unit, month} in whole US cents, the one within the other, at most %d a month" % most)
    return purpose, how_much


def uses_in(seen) -> dict:
    saved = seen.get("saved") or {}
    uses = next((uses for uses, word in WORDS.items() if word == saved.get("purpose")), ())
    return {"what_for": [use for use in USES if use in uses], "how_much": saved.get("limits") or None}


def stands_still(seen) -> bool:
    """The terms let the Broker do more, or cost more, than the person said yes to: nothing is asked of a model until they press once."""
    return bool((seen.get("saved") or {}).get("stands_still"))


def agreed_to(account, found) -> dict | None:
    """What this person let their key to a model do. -> {what_for, how_much, consent, stands_still, models}. models: which ones
    may be chosen, {id, name, says}: no other is asked, so a page offers these and no list of its own. consent: the number of their yes to Tools, another
    one when they took it back and gave it again; None until a model may use Tools. None: it is no key to a model. Refuses 503 while
    the Broker is silent: then nobody can say."""
    try: seen = view_of(account, found, seconds=5)          # the list waits for it
    except Refusal as no:
        if no.status == 503: raise
        return None
    if not seen.get("consent"): return None
    models = [{field: model[field] for field in ("id", "name", "says")} for model in value_of("models")]
    return {**uses_in(seen), "consent": (seen.get("saved") or {}).get("consent_revision"), "stands_still": stands_still(seen), "models": models}


def may_search(account, connection) -> bool:
    """* Did this person let their key look on the internet? No, while the Broker is silent."""
    try: agreed = agreed_to(account, connection_of(eyes_of(account)._replace(only_look=False), connection))      # whoever only looks goes out with no key, so finds none. Nothing is written
    except Refusal as no:
        fault.say_fault("connections", no, None)
        return False
    return agreed is not None and "web" in agreed["what_for"]


def _wrong(say): return Refusal(400, "invalid", "This cannot be set: %s." % say)
