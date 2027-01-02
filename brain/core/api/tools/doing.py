"""Doing what a Tool says: its Steps in the caller's name, the one write they make, and what the session does after it.

A Step that writes only gathers what it wants to write (steps/write.py); here all of it goes in, or nothing. That it may be called was asked in call.py.
"""

from core.api.changes.wait import Waits
from core.api.language import step as language
from core.api.language.check_value import ID
from core.api.nodes import read, settings, write
from core.api.nodes.form import read_lines
from core.api.nodes.once import once
from core.api.nodes.operations import There
from core.api.request.outside import outside, this_moment
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.steps.inputs import node_at, so_far_of
from core.api.steps.linked import all_linked
from core.api.steps.one_step import do_step
from core.api.tools import fits, general, session, taking_jobs
from core.api.tools.inputs import refuse_wrong
from core.api.tools.refused import in_words

ENDS_THE_JOB = ("done", "failed", "put_down")   # the parts of a Tool in a job after which the session has none


def do_reading(caller, tool, inputs, node, first):
    try: done = _do_steps(tool, _so_far(caller, inputs, node), _who(caller, tool))
    except Refusal as no: raise in_words(caller, tool.body, inputs, (), no) from no
    if first:                                   # a yes holds once for a Tool that only reads too
        with as_caller(caller) as base:
            first(base)
    if isinstance(done, Waits):
        return done.then(lambda answer: and_then(caller, tool, inputs, node, [answer]))
    share = general.most_bytes() // max(1, sum(len(times) for times, _ in done))
    results = [_of_step([general.in_size(answer, share) for _, answer in times], many) for times, many in done]
    return and_then(caller, tool, inputs, node, results)


def do_writing(caller, tool, inputs, node, part, request, sent, first):
    who = _who(caller, tool, request)
    try: return _write_all(caller, tool, inputs, node, part, request, sent, first, who)
    except Refusal as no: raise in_words(caller, tool.body, inputs, who["gather"], no) from no


def _write_all(caller, tool, inputs, node, part, request, sent, first, who):
    """All that the Steps gathered, in one write. What must hold is asked once more in that write, because the Steps were worked out before it."""
    alive, lease = {}, tool.body.get("lease")
    try: done = _do_steps(tool, _so_far(caller, inputs, node), who)
    except There as there:                      # what it would make is there: no Step is done, and the answer is that one
        close_the_question(caller, {"already": True, "results": [there.answer]}, request, sent, first)
        return {**and_then(caller, tool, inputs, node, [there.answer]), "already": True}
    ops, ends = who["gather"], caller.session and (part in ENDS_THE_JOB or lease == "end")
    job, rev = _the_job(done, ops) if lease == "take" else (None, None)
    terms = taking_jobs.terms_in_chat(caller, job) if job else None        # read before the write: inside it nobody waits for a second connection

    def before(base):
        if first:
            first(base)
        if part == "reached":
            alive.update(taking_jobs.go_on(base, caller.session, inputs.get("place")))
        _refuse_moved(base, tool, inputs, node)
        if job:                                 # before the Tool's own words: only then are they those of whoever does the job, and not a change of it
            taken = taking_jobs.take(base, caller.session, job, rev, terms)
            alive.update({"until": taken.until.isoformat(), **({"reached": taken.place} if taken.place is not None else {})})

    def after(base, results):
        written = list(results)
        # In this very list, so that the number of the request keeps an answer for each Step and not for each operation.
        results[:] = [_of_step([answer if place is None else written[place] for place, answer in times], many) for times, many in done]
        if ends:
            taking_jobs.leave(base, caller.session)

    def without_operations(base, turn):
        results = []
        before(base)
        after(base, results)
        return results

    try:
        if ops:
            wrote = write.write(caller, ops, request, sent=sent, first=before, last=after)
        else:                                   # all was so already, or it was only a sign of life
            wrote = once(caller, without_operations, request, sent)
    except Refusal as no:
        if job and no.why == "taken":
            raise taking_jobs.who_has_it(caller, job) from no
        if lease == "end" and no.why in ("taken", "over") and tool.trusted and node and taking_jobs.puts_down_what_it_lost(caller, node.id, tool.body["name"]):
            raise Refusal(409, "over", "This job was lost, by silence or because another chat went on with it, so nothing was written in it. The session has put it down now.") from no
        raise
    if wrote.get("already"):                    # then all of this write was taken back: the sign of life, the job and the note of the yes too
        alive.clear()
        close_the_question(caller, wrote, request, sent, first)
    elif ends or lease:
        session.say_changed(caller.session)
    ended = ends and not (wrote.get("already") or wrote.get("again"))
    answer = {**and_then(caller, tool, inputs, node, wrote["results"], ended), **alive}
    if who["told"] and not wrote.get("already"): answer["told"] = list(dict.fromkeys(who["told"]))
    return {**answer, **{word: True for word in ("again", "already") if wrote.get(word)}}


def close_the_question(caller, wrote, request, sent, first):
    """The person said yes, and what they allowed was there already. The yes is noted by itself then, with the answer, so that the question does not go on
    waiting and whoever asked hears of it."""
    if not first or not wrote.get("already"):
        return

    def note(base, turn):
        first(base)
        return wrote["results"]
    once(caller, note, request, sent)


def _the_job(done, ops):
    """-> (the Node that the first Step edits, the version that was read). When nothing had to be changed in it, its answer says both."""
    [(place, answer)], _ = done[0]
    edited = answer if place is None else ops[place]
    return edited["id"], edited["rev"]


def _do_steps(tool, so_far, who):
    """Each Step, once or for each of many. -> for each Step ([(where its first operation stands in what was gathered, or None; its answer)], was it for
    many), or Waits, when it is a Step that waits. Such a one stands alone in its Tool."""
    done = []
    for said in tool.body["steps"]:
        every, step, times = _for_which(said, so_far, who), language.alone(said), []
        for number, each in enumerate([None] if every is None else every):
            gathered = len(who["gather"])
            did = do_step(step, {**so_far, "each": each}, {**who, "work": "%s/%d/%d" % (who["work"], len(done), number)})
            if isinstance(did["answer"], Waits):
                return did["answer"]
            so_far["made"] += did["made"]
            times.append((gathered if len(who["gather"]) > gathered else None, did["answer"]))
        done.append((times, every is not None))
        name, kept = said.get("save_as"), [_kept(answer) for _, answer in times]
        if name:
            so_far["steps"][name] = kept[0] if every is None else {"all": kept}
    return done


def _kept(answer):
    """What a later Step reads at steps.<name>: the `id` of what was made, and the whole `answer`. No version: nothing is written yet."""
    return {"answer": answer, **({"id": answer["id"]} if isinstance(answer, dict) and "id" in answer else {})}


def _of_step(answers, many):
    return answers if many else answers[0]


def _for_which(step, so_far, who):
    """None: once. Else for each of these: {"item"} of a list, or {"id", "record"} of all that are linked to a Node, and never only some of them."""
    every = language.for_each(step, so_far)
    if every is None:
        return None
    if "linked" not in every:
        return [{"item": item} for item in every["items"]]
    said = every["linked"]
    return all_linked(who["caller"], node_at(said["node"], who), said, so_far)


def _so_far(caller, inputs, node):
    """What the Steps of a Tool read. caller: the person behind the call, also when a program of theirs calls."""
    return so_far_of(caller=caller.person, inputs=inputs, node=node and node.id, rev=node and node.rev, record=node and {**node.body, "facts": node.facts},
                     now=this_moment(), settings=settings.values_for(caller))


def _who(caller, tool, request=None):
    """Who acts, and for what work, in the form of steps/README.md. What only a run has is None."""
    return {"caller": caller, "through": {"kind": "Tool", "id": tool.id, "rev": tool.rev, "package": tool.package, "package_name": tool.package_name, "group": tool.group},
            "work": "%s/%s" % (tool.id, request or outside().chance(16).hex()), "gather": [], "told": [],
            "need_run": None, "before_write": None, "place": None, "save_place": None}


# ---- in the write itself

def refuse_misfit(tool, node):
    why = fits.why_not(tool.body, node, this_moment())
    if why:
        raise Refusal(409, "does_not_fit", why)


def _refuse_moved(base, tool, inputs, node):
    """The open Node is still the one the Tool was offered on, and what the caller named beside it is of its Kind."""
    if node is None:
        return
    now = session.look(base, node.id, fits.facts_read(tool.body))
    if now is None or now.rev != node.rev:
        raise Refusal(409, "changed", "What is open has changed. Look at it again.")
    refuse_misfit(tool, now)
    named = [str(inputs[name]).lower() for name in tool.body.get("like_open") or () if name in inputs]
    others = read_lines(base, [id for id in named if ID.fullmatch(id)], {})
    refuse_wrong(fits.unlike_open(tool.body, now, inputs, {id: line.kind for id, line in others.items()}))


# ---- after it

def and_then(caller, tool, inputs, node, results, ended=False):
    """What the session does when the Steps are done: it opens. The answer says in `open` what is open now, and in `job` which job the session has.
    ended: this very write put the job down. With it ended its key, so with that key nothing is asked or opened any more: the caller hears what was done.
    What a Tool wrote is written, whatever cannot be opened or asked after it: a refusal here would be taken for a no, and the same written twice."""
    answer = {"tool": tool.id, "results": results}
    if caller.session is None:
        return answer
    if tool.body.get("opens") and not (ended and caller.through == "job"):
        answer["open"] = _open(caller, tool, results[0] if results and isinstance(results[0], dict) else {})
    if ended or tool.body.get("lease"):
        try: answer["job"] = None if ended else session.now_in(caller).job
        except Refusal:                         # then it is not said which job it has
            if tool.only_reads: raise
    return answer


def _open(caller, tool, answer):
    """Opens the Node of the first answer, or the one that its field names. What may not be opened stays shut, and what was done stays done."""
    node, field = answer.get("id"), tool.body["opens"]
    try:
        if node and isinstance(field, str):
            node = read.get_node(caller, node, {"pieces": ["body"], "fields": [field]}).get("body", {}).get(field)
        if not node:
            return None
        return session.open_node(caller, caller.session, node)["open"]
    except Refusal as no:
        if tool.only_reads and (no.why == "no_session" or no.status not in (400, 404)):
            raise
        return None
