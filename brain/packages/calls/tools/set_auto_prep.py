from base import About
from pkg import Field, Node, Ref, Tool, arg, do
from ..models.meeting import Meeting


class SetAutoPrep(Tool):
    """Say how long before a planned call an agent should write its brief by itself (auto-prep): seconds, e.g. 1800 for 30 minutes;
    0 turns it off for this call. A calendar call with none set is prepped 2 hours (7200) before it starts, where a calendar package makes the job (none
    in this tree does); the runner takes it within this lead."""
    meeting = Ref(Meeting, required=True)
    seconds = Field(integer=True, min=0, max=86400, required=True, note="how many seconds before the call; 0: off")
    steps = [do.edit(on=arg.meeting, set={"prep_lead": arg.seconds})]


class WriteBrief(Tool):
    """Write the brief for a planned call, short enough to read in a minute; every item "headline — one line of detail". Its agenda
    (in order; "you: " first on an item the person speaks to), what to watch out for (each tagged "act: " to do before the call,
    "dont: " not to say, or "know: ", and ending "Learned: " and where: a past call and its second, a page, a link), and the
    questions to ask (each tagged "room: " in the call or "after: " to the chair after it, sharpest first). Read first: the Meeting, the goal, who is coming
    and their pages (What they told you, Next step), and past calls with them. Write nothing you did not read; a guess says so.
    It always says who the call is with: the company (its job to be done, industry, headcount, funding, leadership) and the people
    coming; look each up first, and say Not found where you found nothing. Link them too, with call_with_company and coming_to_call.
    It is its own Brief record, the person's only. A call that already has a Brief About it (a redo) gets edit_brief on that one instead."""
    meeting = Ref(Meeting, required=True)
    goal = Field(max=400, required=True, note="what the person wants from the call: the prep job's wanted, in their words; one you worked out ends \"(guessed)\"")
    company = Field(max=120, required=True, note="the company the call is with, by name; a call with no outside company: your own")
    job = Field(max=60, required=True, note="the job they would hire you for, in a few words: Plan next week's bread orders. Never a category (Software) and never a sentence. Inferred: end it \"(inferred)\", within the 60 and say what from in a \"know:\" watch-out; the company's own home for it is its linked UserJob (set_user_job)")
    industry = Field(max=40, required=True, note="one to three words: Bakery chains. Not found when you looked and found nothing (so for each value of the company)")
    headcount = Field(integer=True, min=0, max=10000000, required=True, note="how many people, one exact number, the low end of a range; 0 when you looked and found nothing")
    headcount_note = Field(max=200, required=True, note="where it is from, and the range when it is one: More than 100, press, May 2030")
    funding = Field(max=40, required=True, note="a value of a few words: Family-owned; or the last round and its sum")
    leadership = Field(max=200, many=True, required=True, note="who runs it, each \"Name — role (source)\": the role in 5 words or fewer, the source last in brackets, never a sentence; most senior first")
    people = Field(max=400, many=True, required=True, note="who is coming from their side, each \"Name — title, and who they are in a line\"")
    agenda = Field(max=200, many=True, required=True, note="the agenda, a line each, in order")
    watch_out = Field(max=400, many=True, required=True, note="what to watch out for, each with where it was learned")
    questions = Field(max=200, many=True, required=True, note="the questions to ask")
    steps = [do.create(as_="brief", body={"kind": "Brief", "goal": arg.goal, "company": arg.company, "job": arg.job, "industry": arg.industry, "headcount": arg.headcount, "headcount_note": arg.headcount_note, "funding": arg.funding,
                                          "leadership": arg.leadership, "people": arg.people, "agenda": arg.agenda, "watch_out": arg.watch_out, "questions": arg.questions, "meeting": arg.meeting}),
             do.link(About, frm="brief", to=arg.meeting),   # filed nowhere: the person's own, as its creator
             do.edit(on=arg.meeting, set={"prep": "ready"})]


class MetCompany(Tool):
    """Say the group met a Company in this call (one of its people was in it): links it to the Meeting and keeps on it that you
    met. When you last met, and how often, its page counts from these links. Use it once per company per call, after met_in_call
    for its people."""
    company = Ref(Node, required=True, note="the id of the Company")
    met_at = Field(max=40, required=True, note="when the call started, RFC 3339 (the Meeting's started_at)")
    meeting = Ref(Meeting, required=True, note="the call: its page lists it under Meetings")
    call = Field(max=120, required=True, note="the call's title, as its page shows it")
    steps = [do.link(About, frm=arg.company, to=arg.meeting),
             do.fact(on=arg.company, body={"kind": "met", "meeting": arg.meeting, "call": arg.call, "at": arg.met_at})]
