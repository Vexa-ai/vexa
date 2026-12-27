"""The Automations that a move, or its way back, would set off or bypass. A mover lists them and goes on only when each was named.

An Automation starts on a record made, edited or ended, on a fact of a kind, or on a link taken out; a link made starts none. A mover's
touches(move) says what it does of these, the way back included:

    makes     the Types it makes records of
    edits     the Types whose records it edits
    facts     (the record's Type, the fact's kind) of the facts it writes
    unlinks   (the Type of an end, the link's code) of the links its way back takes out: the brain says it on both ends

For a Type whose records it makes or edits, every Automation that names the Type anywhere counts: one that writes such records and trusts
only its own writes does not follow a record that the person who runs this wrote last. One that this person may not see is not listed.

They are read at the dry run, again just before a write or a way back and again every few batches of it: one that came meanwhile stops the
run there. One that comes between two such looks may start on what is written until the next.
"""
from .records import Unfit, body_of


def names_kind(value, kind):
    """whether a body names the kind anywhere below its top: a trigger, a step or a condition on that kind"""
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return any((isinstance(one, dict) and one.get("kind") == kind) or names_kind(one, kind) for one in inner)


def starts(trigger, touches):
    """whether something the move does starts this trigger; one of a form not known here counts when it names a Type of the move"""
    on, kind = trigger.get("on"), trigger.get("kind")
    facts, unlinks = touches.get("facts", ()), touches.get("unlinks", ())
    if on == "create":
        return kind in touches.get("makes", ())
    if on == "change":
        return kind in touches.get("edits", ())
    if on == "fact":
        return (kind, trigger.get("fact_kind")) in facts
    if on == "unlink":
        return any(kind == end and trigger.get("link", code) == code for end, code in unlinks)
    if on == "end" or "every" in trigger or "daily" in trigger:
        return False
    return kind in {*touches.get("makes", ()), *touches.get("edits", ()), *(k for k, _ in facts), *(k for k, _ in unlinks)}


def touched(found, touches):
    """the names of those among these Automations that the move sets off or bypasses"""
    names = set()
    for one in found:
        body, trigger = body_of(one), body_of(one).get("trigger")
        triggers = [t for t in (trigger if isinstance(trigger, list) else [trigger]) if isinstance(t, dict)]
        if any(starts(t, touches) for t in triggers) or any(names_kind(body, kind) for kind in (*touches.get("makes", ()), *touches.get("edits", ()))):
            names.add(str(body.get("name") or one["id"]))
    return sorted(names)


def named_all(brain, touches, named):
    """the names, when each is among `named`, else refused; named: None lists them and refuses nothing"""
    ids = [one["id"] for one in brain.of_kind("Automation")]
    brain.refresh(ids)                                  # as they are now, not as they were read before
    names = touched([one for one in map(brain.get, ids) if one and not one.get("ended")], touches)
    unnamed = [name for name in names if named is not None and name not in named]
    if unnamed:
        raise Unfit("these Automations are set off or bypassed by the move or its way back: %s. Name each in --automations to go on" % ", ".join(unnamed))
    return names
