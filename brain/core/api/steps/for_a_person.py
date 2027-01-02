"""For whom does an Automation work: by their living Grant, and then in the Group they have for themselves. Who may do what there, the database says."""

from core.api.connections import grant
from core.api.language import target
from core.api.request.forms import BROKER
from core.api.request.refusal import Refusal
from core.api.steps.inputs import HEAD, connection_of, is_automation, is_id, node_at, open_node


def by_their_grant(so_far, who):
    """who, for work that is done for a person: its Caller names them and their Grant, so the database asks at every read and write whether
    the Grant still lives."""
    begun = so_far.get("trigger") or {}
    if not is_automation(who) or not begun.get("person"): return who
    if not is_id(begun.get("grant")): raise Refusal(409, "connect_first", "it is not said by which Grant this is done")
    return dict(who, caller=who["caller"]._replace(**by_grant(begun["person"], begun["grant"])))


def by_grant(person, grant):
    """The fields of a Caller that works for this person. It names no Group: then the database holds it to the one they have for themselves."""
    return {"acts_for": person, "grant": grant, "group": None}


def act_for(step, so_far, who):
    """From this Step on the work is for this person, by their living Grant: what comes after reads and writes only what they may, and only while it lives. Without their
    Grant the work ends."""
    person, theirs = their_grant(target.node_said({"of": step["of"], "grant": step["grant"]}, so_far), so_far, who)
    return {"for": {"person": person, "grant": theirs["id"]}}


def is_from_broker(so_far):
    """The Fact that began this is an event of a service, and the Broker wrote it."""
    of = so_far.get("fact_from") or {}
    return is_event(of.get("by"), str(of.get("source")), so_far.get("fact") or {})


def is_event(by, source, body):
    """An event of a service, as core_outside_event of core/sql/access has it. Only the Broker brings one: anybody may write a Fact that calls itself so."""
    return body.get("kind") == "hook" and by == BROKER and source.startswith("broker:")


def living_grant(person, connection, so_far, who):
    """Their Grant for this Connection. It must live now, the Broker must have the key, and it must name the Account that acts here: so it counts
    for each Automation of that Account, and one Account serves one Package only. What began the work is read once more as them: the database refuses it when they do not see it,
    for what is done for them would tell them of it."""
    got = grant.grant_of(who["caller"], person, connection)
    if got is None or got["state"] != "active" or got["automation"] != who["caller"].account:
        raise Refusal(409, "connect_first", "there is no living Grant for this")
    if so_far.get("node"): open_node(who["caller"]._replace(**by_grant(person, got["id"])), so_far["node"], HEAD)
    return got


def their_grant(form, so_far, who):
    """-> (the person, their Grant), of the words `of` and `grant`, as language/target.node_said gives them."""
    person = node_at(form["of"], who)
    return person, living_grant(person, connection_of(form["grant"], so_far, who), so_far, who)


def own_collection(form, so_far, who):
    """-> (the Collection, the fields of the Caller), as write.place_of gives it: one that each Group has for itself, of the person. The database puts a thing into the one of the
    Group the work is done in."""
    person, theirs = their_grant(form, so_far, who)
    acting = by_grant(person, theirs["id"])
    return node_at(form["own"], dict(who, caller=who["caller"]._replace(**acting))), acting
