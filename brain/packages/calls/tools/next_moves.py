from base import About, Attended, Filed
from jobs import MakeAgentJob
from people import Person
from pkg import Field, Node, Ref, Tool, arg, do
from ..models.meeting import Meeting
from ..models.action_point import ActionPoint
from ..setup.recap_practice import FollowCallPractice, NextMovesPractice, RecapPractice


class NextMoves(Tool):
    """Call unasked when the person, in chat, opens or talks about a call, person or company. page: its id (after ?o= in
    its address). Read it (get_node, include body) and the practice Next moves (job_rules), then offer the 2 or 3 moves most worth making now, a line each."""
    page = Ref(Node, required=True, note="the id of the page they have open")
    steps = [do.walk(node=arg.page, kind=103, dir="in", depth=1), do.find(kind="JobPractice", where={"all": [{"path": "record.job", "op": "eq", "value": NextMovesPractice.job}]}, lim=5)]


class FollowCall(Tool):
    """Call first when the person asks you to listen to, follow or take part in a call. meeting: the bot's call record (it has a
    vexa_id). It answers what is linked to the call (its Transcript, for read_transcript) and the practice Follow a live call:
    read that with job_rules and do what it says. No Transcript listed: this sign-in may not read the call's words (seeing the call
    does not give it); say so to the person and ask them to share the Transcript. A call's words are read only with read_transcript,
    never from the call's page in a browser."""
    meeting = Ref(Meeting, required=True)
    steps = [do.walk(node=arg.meeting, kind=103, dir="in", depth=1), do.find(kind="JobPractice", where={"all": [{"path": "record.job", "op": "eq", "value": FollowCallPractice.job}]}, lim=5)]


# What an agent writes after a call (offered while it has the Meeting open)
class NameCall(Tool):
    """Name a call that has no title (Untitled Meet call), or only a booking's own words for it, from what it was about: a short line
    a person would search for, such as "Which oven for the second bakery?". Never the people in it (the page shows them beside the title)
    and never a booking's words, such as "web between Ruth Ames and Leo Brandt" or "30 min meeting with Ruth": those count as no title.
    Leave a call its calendar named for its subject alone."""
    meeting = Ref(Meeting, required=True)
    title = Field(max=120, required=True, note="a short line, what the call was about; no names of the people in it")
    steps = [do.edit(on=arg.meeting, set={"title": arg.title, "named_by": "agent"})]


class SameCall(Tool):
    """Say a bot's call record is the planned call from the calendar (the same call: the planned Meeting's meeting_url holds the
    bot's native_meeting_id, at about the same time). The bot's page then shows the planned call's brief under Prep. Once a call."""
    meeting = Ref(Meeting, required=True, note="the bot's call record (it has a vexa_id)")
    planned = Ref(Meeting, required=True, note="the planned call from the calendar (source calendar)")
    steps = [do.link(About, frm=arg.meeting, to=arg.planned)]


class SuggestTitle(Tool):
    """While a call runs (or after), suggest a title from what it is about, a short line a person would search for. The page
    shows it with Use it; the person decides. Use name_call instead once the call ended and it has no title, or only a booking's words for it."""
    meeting = Ref(Meeting, required=True)
    title = Field(max=120, required=True)
    steps = [do.edit(on=arg.meeting, set={"suggested_title": arg.title})]


class RecapCall(Tool):
    """Say what the call came to, in two or three sentences: who wanted what, what was answered, what stays open. Plain words,
    no headings. A newer recap is read over an older one. Then, when a person is in this chat and someone outside their team was
    in the call, go on unasked to the follow-up email: write it short, as the person would, with only what was agreed and who
    does what by when (never a private note, nor a guess), with no call times in it; show it whole in the chat with who it
    goes to and the subject, and ask what to change. Change it until they are happy. Send it from the person's own email only
    once they say to send it: a recap, an earlier yes or a line in the call is not that. With no one in the chat, only draft it."""
    meeting = Ref(Meeting, required=True)
    text = Field(max=2000, required=True, note="two or three sentences")
    steps = [do.fact(on=arg.meeting, body={"kind": "summary", "text": arg.text})]


class ExtractRecords(Tool):
    """Send in a call you recorded elsewhere and get back records: the people, companies, action points and topics in it. It files
    the call and its words in your own Meetings and opens a recap job for it (the practice "Recap this call"); once that job is
    finished, the records are linked to the Meeting (get_node it with links). Only you see the call, its words and the job."""
    title = Field(max=300, required=True)
    started_at = Field(max=40, required=True, note="when the call started, RFC 3339 with a zone")
    participants = Field(max=200, many=True, required=True, note="who was in it, by name")
    text = Field(max=200000, required=True, note="the transcript, one turn a line: \"Name: words\"")
    opens = True
    steps = [do.create(as_="m", body={"kind": "Meeting", "title": arg.title, "started_at": arg.started_at, "source": "sent_in", "attendees": arg.participants}),
             do.link(Filed, frm="m", to={"$account": "meetings"}),
             do.create(as_="t", body={"kind": "CallText", "text": arg.text, "participants": arg.participants}),
             do.link(About, frm="t", to="m"),
             do.link(Filed, frm="t", to={"$account": "meetings"}),
             # the sender's own job, filed nowhere: only they (and their own sessions) see and claim it
             do.use(MakeAgentJob, title=RecapPractice.job, practice="Meeting", more=" This call was sent in: its words are its CallText (linked About it), not a Transcript.",
                    handle="job", link=About, link_to="m")]


class TellExchange(Tool):
    """Add one turn of "what they told each other": who, what they did (opened, asked, answered, added, pushed back), what they
    said in three to six sentences with its figures and reasons, and the second of the call it starts at. Add them in the call's
    order, one for each subject (about one for every three minutes of talk, never one for every reply: a question, its answer and
    what came of it are one turn), only what matters to someone who missed the call. Name every item, company and person in it as
    [[name|id]] (find it, or add_topic it, first): the page draws each as a chip. None is left as plain words. Write figures in
    digits with their unit (12 ovens, 5%, $100): the page draws each as a chip too. While a call is going on, add each
    subject as soon as it has been said, in the call's order, and keep reading on until the call ends; then recap_call, and
    name_call when it has no title or only a booking's words for it ("web between Ruth Ames and Leo Brandt"), without being asked."""
    meeting = Ref(Meeting, required=True)
    who = Field(max=120, required=True, note="the speaker's name, as the transcript has it")
    act = Field(values=["opened", "asked", "answered", "added", "pushed back", "agreed", "decided"], required=True)
    text = Field(max=3000, required=True, note="what they said, with its figures and reasons; each Topic, Company or Person it names written [[its name|its id]], so the turn links it (never a name in prose)")
    said_at = Field(max=20, required=True, note="where in the call it starts: its offset from the start, m:ss or h:mm:ss (10:40), never the clock time")
    steps = [do.fact(on=arg.meeting, body={"kind": "exchange", "who": arg.who, "act": arg.act, "text": arg.text, "said_at": arg.said_at})]


class HideTurn(Tool):
    """Hide one turn of "what they told each other" that was told wrong or is told again better (tell_exchange the new one
    first): the page no longer draws it, and the fact stays in the record's history. turn names it as the page does:
    |<its said_at>|<its text>, both exactly as that exchange fact has them."""
    meeting = Ref(Meeting, required=True)
    turn = Field(max=3100, required=True, note="|<said_at>|<text> of the exchange fact, word for word")
    why = Field(max=200, required=True, note="why it is hidden: told again with its items linked")
    steps = [do.fact(on=arg.meeting, body={"kind": "hidden", "of": arg.turn, "why": arg.why})]


class AddActionPoint(Tool):
    """Add an action point the call agreed: what, who said they would do it (the name heard), the second it was agreed at.
    It waits as Suggested until the person accepts or dismisses it, also when someone in the call committed to it.
    It stays the person's own: filed nowhere, so never where the Meeting is shared; it shows on the call's
    page to them."""
    meeting = Ref(Meeting, required=True)
    title = Field(max=300, required=True, note="what is to be done, in one line")
    owner_name = Field(max=120, required=True, note="who does it, by the name heard in the call")
    said_at = Field(max=20, required=True, note="the second of the call it was agreed at")
    quote = Field(max=400, required=True, note="the words said at that moment, verbatim from the transcript (a sentence or two)")
    steps = [do.create(as_="ap",body={"kind": "ActionPoint", "title": arg.title, "owner_name": arg.owner_name, "said_at": arg.said_at, "quote": arg.quote,
                                       "stage": "suggested"}),
             do.link(ActionPoint.meeting, frm="ap", to=arg.meeting)]


class MetInCall(Tool):
    """Say a Person of the group was in this call (a speaker or attendee you can name in full): it links them to the Meeting and
    keeps on them that you met. When you last met, and how often, their page counts from these links. Add the Person first with add_person when they are new and named in full."""
    meeting = Ref(Meeting, required=True)
    person = Ref(Person, required=True)
    call = Field(max=120, required=True, note="the call's title, as its page shows it")
    met_at = Field(max=40, required=True, note="when the call started, RFC 3339 (the Meeting's started_at)")
    steps = [do.link(Attended, frm=arg.person, to=arg.meeting), do.fact(on=arg.person, body={"kind": "met", "meeting": arg.meeting, "call": arg.call, "at": arg.met_at})]


class NotLinkedInCall(Tool):
    """Say which of a call's people no Person matches exactly, or several do: the names as the call showed them, every one of
    them (an empty list: none left). The call's page offers to link or add each one. It replaces the call's list; it links nobody."""
    meeting = Ref(Meeting, required=True)
    names = Field(max=300, many=True, required=True, note="the ambiguous and the unmatched names, each as the call showed it, its note left out")
    steps = [do.edit(on=arg.meeting, set={"not_linked": arg.names})]
