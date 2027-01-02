"""Who pays for a job that the agent beside the core does, and for which model: the person's own key, the key of the Brain, or nobody, and why.

A key of the Brain is one that a Keeper connected and let pay for everybody who has none. Which it is stands in the Setting `paying_key`, and that it may be used
so says the Broker, which holds it: neither alone puts anybody's key to use for others.
"""

from core.api.connections.model import spent
from core.api.connections.described import may
from core.api.connections.list import connections
from core.api.nodes import read, settings
from core.api.nodes.find import find
from core.api.request.forms import ALL, Caller
from core.api.request.refusal import Refusal
from core.api.request.remembered import Memory
from core.api.tools import job_form

A_MODEL = ("name", "connection", "consent")     # what says which model, as in shared/contracts/jobs/jobs.schema.json#model/required. They belong together: one is never taken from the job and another from elsewhere
KEPT = Memory(5)            # seconds: so long what the Broker said of the key counts, and so late another process hears that the day is full
LAST = Memory(600)


def paying() -> dict | None:
    """* The key of the Brain, as the Broker says it stands: {connection, provider, today, month, full_until}. The sums are in millionths of a dollar. None: there is
    none, it is switched off, or the Broker is silent for long. Never inside an open write: it asks the Broker."""
    key = settings.value_of("paying_key")
    if key is None: return None
    known = KEPT.get(key)
    if known is None:
        said = spent(key)
        if said is None: said = LAST.get(key) or {}         # silent for a moment: what it said last still stands. A question that is to be paid asks it anyway
        else: LAST.keep(key, said)
        known = {"connection": key, **said} if said else {}
        KEPT.keep(key, known)
    return known or None


def ask_anew(key):
    """* The Broker just said that this key does not pay now. The job is put down, and is not to be named again at once by what it said before."""
    KEPT.forget(key)


def can_pay() -> str | None:
    """* Its Connection, when it pays for a job now."""
    known = paying()
    return known["connection"] if known and known["full_until"] is None else None


# ---- for the person who looks

def who_pays(caller) -> dict:
    """* For the person who looks: {by: "own", "brain" or "none", provider, why?, until?, terms?, spent?}. provider: whom the words of a job go to, as people know it.
    why, of none: `agree`: the Brain would pay, once they say yes to the text number `terms`; `choose`: they have a key and chose no model; `unread`: they have a key,
    and what for nobody can say now, for the Broker is silent: ask again in a minute; `not_set`: the Brain would pay, and its Settings name no model that is
    offered, or no limit: a Keeper of the Brain sets them; `full`: the bound of the
    day is reached, until `until`; `off`: there is no key to pay. spent: for a Keeper of the Brain, today and this month."""
    beforehand: dict = next((work["model"]["for_automations"] for work in job_form.declared() if "for_automations" in work.get("model", {})), {})
    said = _said_by_hand(caller, beforehand["kind"]) if beforehand else {}
    known = paying()
    seen = {"spent": {name: known[name] for name in ("today", "month")}} if known and may(caller, "decide", ALL) else {}
    if beforehand and said.get(beforehand["connection"]):
        return {"by": "own", "provider": _named(caller, said[beforehand["connection"]]), **seen}
    keys = connections(caller, agreed=True)
    for says, why in (("agreed", "choose"), ("unread", "unread")):
        has_key = next((one for one in keys if one.get(says)), None)
        if has_key: return {"by": "none", "why": why, "provider": has_key["title"], **seen}
    terms = beforehand.get("brain_pays")
    if not known or not terms: return {"by": "none", "why": "off", "provider": None}
    told = {"provider": known["provider"], "terms": terms["terms"], **seen}
    if not _brain_is_set(terms): return {"by": "none", "why": "not_set", **told}
    if said.get(terms["agreed"]) != terms["terms"]: return {"by": "none", "why": "agree", **told}
    if known["full_until"] is not None: return {"by": "none", "why": "full", "until": known["full_until"], **told}
    return {"by": "brain", **told}


def _named(caller, connection):
    try: return read.get_node(caller, connection, {"pieces": ["body"]})["body"].get("service")
    except Refusal as no:
        if no.status != 404: raise
        return None                         # it is gone: the job says so when it is taken


# ---- for a job that waits, or is taken

def paid_by(work):
    """Where the person says which model does the job, and what it may cost, for core_waiting_jobs: the fields of what was asked for, and those of the Node of their own.
    The two parts of model_for, each in a field for a field: the limit of money, and the model as a whole, whose name is one of those that are offered.
    While the key of the Brain can pay, `brain` is what must stand on that Node when neither names a model: that they agreed to it."""
    offered = [model["id"] for model in settings.value_of("models")]

    def parts(most_cents, fields): return [{most_cents: True}, {fields[name]: offered if name == "name" else True for name in A_MODEL}]
    fields = work["model"]
    beforehand = fields.get("for_automations")
    brain = beforehand and beforehand.get("brain_pays")
    agreed = {"brain": {brain["agreed"]: [str(brain["terms"])]}} if brain and can_pay() and _brain_is_set(brain) else {}
    return {"needs": parts(work["most_cents"], fields),
            "beforehand": beforehand and {"kind": beforehand["kind"], "needs": parts(beforehand["most_cents"], beforehand), **agreed}}


def _brain_is_set(brain): return all(all(_for_the_brain(brain, by_itself)) for by_itself in (True, False))


def _for_the_brain(brain, by_itself):
    """-> (which model does it where the Brain pays, the limit): Settings of the whole Brain, for the money is not the person's. None for a model that is not
    offered, and for a limit that is not set."""
    set_, offered = settings.values(fresh=True), [model["id"] for model in settings.value_of("models")]
    name, most_cents = by_itself and set_.get(brain.get("name_by_itself")) or set_.get(brain["name"]), set_.get(brain["most_cents"])
    return name if name in offered else None, most_cents


def model_for(written, work, press):
    """What the key says of the model, and the most the job may cost. A person who pressed may have said it in what they asked for. What an Automation wrote
    there is nobody's yes. What it does not say, the person said once, beforehand, on a Node of their own: the model as a whole, and the limit by itself.
    Who chose none, and agreed to it, is paid for by the Brain, while its key can do so. Whoever chose one never is, also when it fails.
    `use`: what the Broker lets this key ask (core/api/connections)."""
    fields, asked, for_all = work.get("model") or {}, written.asked(work).body, {}
    on_job = {} if press.by_grant else asked
    chosen, most_cents = {name: on_job.get(fields.get(name)) for name in A_MODEL}, on_job.get(work.get("most_cents"))
    beforehand = fields.get("for_automations")
    if beforehand and not (any(chosen.values()) and most_cents):
        said = _said_by_hand(written.caller, beforehand["kind"])
        if not any(chosen.values()):
            chosen, terms = {name: said.get(beforehand[name]) for name in A_MODEL}, beforehand.get("brain_pays")
            brain = can_pay() if terms and not chosen["connection"] and said.get(terms["agreed"]) == terms["terms"] else None
            if brain:
                name, most_cents = _for_the_brain(terms, bool(press.by_grant))
                if not (name and most_cents): raise Refusal(409, "refused", "The Brain would pay for this job, but its Settings name no %s. A Keeper of the Brain can change that there."
                                                                            % ("limit for it" if name else "model that is still offered"))
                chosen, for_all = {"name": name, "connection": brain, "consent": terms["terms"]}, {"for_all": most_cents}
        most_cents = most_cents or said.get(beforehand["most_cents"])
    if not (all(chosen.values()) and most_cents): raise Refusal(409, "refused", "The person did not say which model may do this job, and what it may cost.")
    if chosen["name"] not in [model["id"] for model in settings.value_of("models")]:
        raise Refusal(409, "refused", "The model for this job is no longer offered. Its person chooses another.")      # and nobody does it for them: they pay
    use = "notes" if "follows" in work else "task" if asked.get(work.get("search")) and not job_form.once_of(written, work) else "chat"
    return {**chosen, "asked_at": press.asked_at.isoformat(), "use": use, **for_all}, most_cents


def _said_by_hand(caller, kind):
    """The text of the person's one own Node of this Kind, if they wrote it themselves, by a press. Else nothing: what an agent or an Automation wrote there
    in their name is no yes to spend their money, and of two nobody can say which one holds. A Kind may forget who wrote an earlier text (its `keep`): a press that
    is of an earlier one says nothing of this. It is read as the person themselves, for only who may change a Node is told who wrote it."""
    caller, own, after = Caller(caller.account, "browser"), [], None
    while True:                         # to the last page: what others share with the person stands among them
        page = find(caller, kind=kind, fields=[], after=after)
        own += [node["id"] for node in page["nodes"] if node["owner"] == caller.account]
        after = page.get("next")
        if after is None: break
    if len(own) != 1: return {}
    found = read.get_node(caller, own[0], {"pieces": ["body", "facts"], "facts": {"most": 1, "kinds": ["node.create", "node.edit"]}})
    last = found["facts"][0] if found.get("facts") else None
    by_hand = last and last["source"] == "core" and last["body"].get("hand") == "press" and last["by"] == caller.account and last["body"]["rev"] == found["rev"]
    return found.get("body", {}) if by_hand else {}
