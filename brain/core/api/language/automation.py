"""A whole Automation: whether it can work, and whether it keeps to the Settings. A Mapping is held to its Settings here too."""

from core.api.language import check_value as form
from core.api.language import condition, step, target, trigger
from core.api.language.functions import NUMBER, is_a
from core.api.language.functions.time import DAY
from core.api.language.twice import harm_of_again, steps_of
from core.api.language.value import is_operation, paths_of

FOR_A_FAILURE = ("edit", "link", "add_fact", "end", "bring_back")         # what may hang on a condition, once something failed
MAPPED_PERSON = {"op": "get", "args": ["fact.fields.person"]}             # the Worker wrote it, not the service
WHOM_IT_IS_FOR = {"op": "get", "args": ["trigger.person"]}                # the Worker finds them at each run, by their living Grant


def check_automation(body):
    """* What is wrong with it. What goes together is asked once each part has a right form."""
    wrong = form.looked_through(body, lambda place: BODY(body, place))
    return wrong or (form.looked_through(body, lambda place: _together(body, place)) + harm_of_again(body))[:form.MOST_TOLD]


# ---- Its parts

def _scope(said, place):
    """Where what begins it lies: a Collection, or the own one that each has of it."""
    if isinstance(said, dict): form.object_of({"own": form.node_written_out})(said, place)
    else: form.node_written_out(said, place)


def _when(said, place): condition.check(said, place.reading(step.ROOTS - {"steps", "answer", "failure"}))


def _step(said, place): step.check(said, place.reading(step.ROOTS - {"failure"}))


def _step_for_a_failure(said, place):
    """A Step, or {when, step}: only when the failure was such a one."""
    place = place.reading(step.ROOTS)
    if not isinstance(said, dict) or "op" in said: return step.check(said, place)
    form.object_of({"when": condition.check, "step": step.check})(said, place)
    if isinstance(said.get("step"), dict) and said["step"].get("op") not in FOR_A_FAILURE:
        place.at("step").say("under a condition is one of %s" % ", ".join(FOR_A_FAILURE))


BODY = form.object_of(
    {"kind": form.one_of("Automation"), "name": form.text_of(1, 120), "run_as": form.text_like(form.ID, "the id of an Account"), "scope": _scope,
     "trigger": trigger.check, "steps": form.list_of(_step)},
    {"when": _when, "on_fail": form.list_of(_step_for_a_failure)})


# ---- What goes together

def _together(body, place):
    steps = steps_of(body, "steps") + steps_of(body, "on_fail")
    for one in trigger.triggers_of(body["trigger"]): _fits(one, body["scope"], steps, place)
    step.check_kept([(place.at(where), said) for where, said in steps])


def _fits(one, scope, steps, place):
    """What began it says what it may do. Only an event the Broker brought names a person whom a service knows."""
    by_broker, by_mapping = (one.get("on") == "fact" and one["fact_kind"] == kind for kind in ("hook", "mapped"))
    works_by = one.get("grant") or one.get("for_each", {}).get("grant")          # whose trigger goes by a Grant works for that person from the start
    if isinstance(scope, dict) and (trigger.is_clock(one) or "grant" in one):
        place.at("scope").say("of each person goes only with something that was written, and no grant")
    for where, said in steps:
        here = place.at(where)
        if said["op"] == "map" and not by_broker: here.say("needs a trigger on the Fact hook: only the Broker brings an event of a service")
        if target.names_in_my_group(said) and not works_by: here.say("my_group is that of the person this works for: act_for comes before it, or the trigger has a grant")
        if said["op"] == "act_for" and works_by: here.say("works for somebody already: it does so once, and not when the trigger has a grant")
        for person, grant, what in _done_for_a_person(said):
            if not (by_broker and _reads_the_fact(person) or by_mapping and person == MAPPED_PERSON or _is_who_gave_the_grant(person, grant, one)
                    or person == WHOM_IT_IS_FOR and grant == works_by):
                here.say("%s: a service names them, or it is trigger.person, by the same grant" % what)
        if said["op"] == "act_for": works_by = said["grant"]


def _done_for_a_person(said):
    """[(the person, by which Grant, what is done)], where the person is a value: whoever writes the field it is read from would choose them. One found by
    a name is not here: who wrote that name is asked when it is done."""
    within = said.get("within", []) if said["op"] == "make" else []
    found = [(one["of"], one["grant"], "puts something into a person's own Collection")
             for one in (within if isinstance(within, list) else [within]) if isinstance(one, dict) and "own" in one and is_operation(one["of"])]
    if said["op"] == "link" and target.is_a_grant(said["dst"]) and is_operation(said["dst"]["of"]):
        found.append((said["dst"]["of"], said["dst"]["grant"], "ties something to a person's Grant"))
    if said["op"] == "act_for" and is_operation(said["of"]): found.append((said["of"], said["grant"], "works for a person"))
    if said["op"] == "ask_service" and is_operation(said.get("as")): found.append((said["as"], said["connection"], "asks a service as a person"))
    return found


def _reads_the_fact(said): return said["op"] == "get" and all(path.startswith("fact.") for path in paths_of(said))


def _is_who_gave_the_grant(person, grant, one):
    """The trigger goes by the same Grant, and this is whose it is. A clock may go over the persons themselves: then it is the Node."""
    each = one.get("for_each", {})
    by_the_same = grant in (one.get("grant"), each.get("grant"))
    return by_the_same and (person == WHOM_IT_IS_FOR or each.get("kind") == "User" and person == step.OPEN_NODE)


# ---- Does it keep to the Settings

def over_settings(body, settings):
    """* What of an Automation or a Mapping is more than the Settings allow. One that nobody set allows nothing."""
    place = form.Place()
    for where, name, most in _asks_for(body):
        limit = settings.get(name)
        if not is_a(NUMBER, limit) or most > limit: place.at(where).say("asks for %d, and the Setting %s allows %s" % (most, name, limit))
    for one in trigger.triggers_of(body.get("trigger", {})):
        shortest, every = settings.get("schedule_min_seconds"), trigger.with_its_time(one, settings).get("every")
        if is_a(NUMBER, every) and not (is_a(NUMBER, shortest) and every >= shortest):     # no number: no such Setting is known, and runs/load.py puts it aside
            place.at("trigger").say("is every %d seconds, and the Setting schedule_min_seconds allows %s" % (every, shortest))
    return place.wrong


def _asks_for(body):
    """(where, the Setting that bounds it, how much of it is asked)."""
    if "max_items" in body: yield "max_items", "mapping_items", body["max_items"]
    if "limit" in body.get("next", {}): yield "next.limit", "request_pieces", body["next"]["limit"]
    for part, name in (("steps", "automation_steps"), ("on_fail", "automation_on_fail")):
        if part in body: yield part, name, len(body[part])
    for one in trigger.triggers_of(body.get("trigger", {})):
        lead = one.get("for_each", {}).get("due", {}).get("lead")
        if is_a(NUMBER, lead): yield "trigger.for_each.due.lead", "due_lead_seconds", lead       # one that is worked out is cut to the Setting then
    for said in form.every_operation(body):
        ahead = said["args"][0] if said["op"] == "now_plus" else 0
        if is_a(NUMBER, ahead) and ahead > 0: yield "", "now_plus_days", -(-ahead // DAY)                                # whole days, rounded up
