"""How does an Automation ask an outside service, page by page?"""

import collections
import json

from core.api.connections import ask
from core.api.language import mapping
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.steps import for_a_person
from core.api.steps import map as mapped
from core.api.steps.inputs import connection_name, connection_of, fields_of, needed, node_of, number, setting
from core.api.steps.write import with_cause


def ask_service(step, so_far, who):
    """Asks, writes the answer down by a Mapping when the Step names one, and goes on while there is more.

    Done again after a stop it asks from its first page, or from the place it keeps. Each question has the same number then, so the service
    hears it once, and what was written is found under its name."""
    connection, call = connection_of(step["connection"], so_far, who), needed(step["call"], so_far, "call")
    about = node_of(step["about"], so_far, who) if "about" in step else None
    by, written_by = mapped.mapping_of(step["mapping"], so_far, who) if "mapping" in step else (None, {})
    inputs, person = fields_of(step.get("inputs") or {}, so_far), None
    if step.get("as") not in (None, "self"): person = needed(step["as"], so_far, "as")
    may_go_out = _guard(connection, person, so_far, who)
    who = with_cause(who, about or who["through"]["id"], ["ask_service", connection, call, inputs, person])
    source = {"connection": connection_name(connection, who), "person": person, "about": about, "inputs": inputs}

    pages, node = written_by.get("next"), so_far.get("node")
    sent = mapping.sent_from(who["place"](by, node), written_by) if pages and pages.get("resume") else None
    made, wrote, refused = [], 0, collections.Counter()
    for _ in range(_most_pages(pages, so_far)):
        asked = number(who["work"], "ask" if sent is None else "ask#" + json.dumps(sent, sort_keys=True))
        by_whose_grant = may_go_out()
        answer = ask.ask(who["caller"]._replace(**by_whose_grant), connection, call, {**inputs, **(sent or {})}, asked)
        if by:
            # What came for a person is written by their Grant too: once it ended, nothing more of theirs is kept.
            writes = dict(who, caller=who["caller"]._replace(**by_whose_grant)) if person else who
            came = mapped.write_nodes(answer, by, written_by, so_far, writes, dict(source, asked=asked))
            made, wrote, refused = made + came["made"], wrote + came["wrote"], refused + came["refused"]
        if not pages: return {"answer": answer, "made": made, "wrote": wrote, "refused": refused}
        turn = mapping.next_page(answer, written_by, sent)
        if turn["state"] == "wrong": raise Refusal(422, "could_not_work", turn["why"])
        if pages.get("resume"): who["save_place"](by, node, turn["keep"])
        if turn["state"] == "end": return {"answer": answer, "made": made, "wrote": wrote, "refused": refused}
        sent = turn["send"]
    # Only one that keeps its place may stop here: the next run goes on from it. Without that the rest would be lost in silence.
    if not pages.get("resume"): raise Refusal(413, "too_big", "the answer has more pages than one Step reads")
    return {"answer": answer, "made": made, "wrote": wrote, "refused": refused}


def _most_pages(pages, so_far):
    if not pages: return 1
    most = setting(so_far, "request_pieces")
    return min(pages.get("limit", most), most)


def _guard(connection, person, so_far, who):
    """-> a function that is asked right before each question goes out, and gives whose Grant it goes by. A Grant that ended a moment ago stops the next page, as it stops the
    next write; whether the Connection may still be used, the database says at each question."""
    def may_go_out():
        if who["need_run"]:
            with as_caller(who["caller"]) as base: who["need_run"](base)
        if person is None: return {"acts_for": None, "grant": None, "group": who["through"]["group"]}        # as itself, also when the work was begun for a person
        return for_a_person.by_grant(person, for_a_person.living_grant(person, connection, so_far, who)["id"])        # which calls it names, the Broker holds us to

    return may_go_out
