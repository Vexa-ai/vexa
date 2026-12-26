from jobs import JobPractice
from pkg import Seeded, text_file
from .groups import CallRecords


# Each practice below is data: a JobPractice whose base is a file of practices/. public: whoever works a job reads it, and every
# install writes it as shipped. A person steers it with rules of their own (steer_job, edit_rule), which an install never touches.
class RecapPractice(Seeded):
    """How a call is recapped, as data: the group's JobPractice "Recap this call", its base read from practices/recap-this-call.md
    when the package compiles. Every recap job's how only points here; the person steers it over MCP (steer_job, edit_rule),
    and the runner hands the rules in use to every run."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Recap this call", "role": "meetings", "base": text_file("practices/recap-this-call.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}


class LinkPeoplePractice(Seeded):
    """How a call's people become Person records, as data: the group's JobPractice "Link this call's people", its base read
    from practices/link-call-people.md. Exact matches only (email, then the same words of a name, speaker_names included); one
    nobody matches is added as a new Person (an email, or a name of two words or more), never an ambiguous one; the call is linked
    to its people's companies. Done over MCP as the person's own agent (find, add_person, edit_person, met_in_call,
    not_linked_in_call), under their own rights, so it needs no code on their machine and reads only the Persons they may read."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Link this call's people", "role": "meetings", "base": text_file("practices/link-call-people.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}


class LinkPastPeoplePractice(Seeded):
    """How a person's past calls get their people, as data: the group's JobPractice "Link my past calls' people", its base read
    from practices/link-past-calls-people.md. One job a person (Meetings' PastCallsPeopleJob files it in their own Meetings): it
    follows "Link this call's people" for each completed call that names anybody. Over MCP as their own agent, under their own rights."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Link my past calls' people", "role": "meetings", "base": text_file("practices/link-past-calls-people.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}


class MergeDuplicatesPractice(Seeded):
    """How duplicate Persons and Companies become one, as data: JobPractice "Merge duplicate people". Two records of one person make
    name matching refuse. Links move to the kept record, then the other is ended (never erased) with a same-as link, so it can
    come back."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Merge duplicate people", "role": "any", "base": text_file("practices/merge-duplicate-people.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}


class NextMovesPractice(Seeded):
    """How an agent helps unasked with the open page, as data: the group's JobPractice "Next moves", which next_moves points at.
    The person steers it."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Next moves", "role": "any", "base": text_file("practices/next-moves.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}


class FollowCallPractice(Seeded):
    """How a call is followed while it runs, as data: the group's JobPractice "Follow a live call", which follow_call points at
    and which Jobs finds by its intent, listen. The person steers it."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Follow a live call", "role": "any", "intent": "listen", "base": text_file("practices/follow-a-live-call.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}


class UpdateCallPractice(Seeded):
    """How Update on a call's page is done, as data: the group's JobPractice "Update this call" (intent update, record_kind
    Meeting), which use_ref picks over Jobs' generic "Update this page" for a Meeting (by intent and the record's kind).
    Before the call it redoes the prep in its own job, after the call the recap; every changed field cites its source. The person
    steers it."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Update this call", "role": "any", "intent": "update", "record_kind": "Meeting", "base": text_file("practices/update-this-call.md"),
            "version": "v1", "last_change": "The package's default, from Calls"}


# The prep job: one AgentJob "Prep this call" (role meetings) whose how is written once, in its practice. prep_call and redo_prep
# make it by hand (first checking for a prep already on its way); a calendar package makes it for a call still ahead.
class PrepPractice(Seeded):
    """How a planned call is prepped, as data: the group's JobPractice "Prep this call", its base read from
    practices/prep-this-call.md. Every prep job's how only points here (Calls' PrepJob, a calendar package's auto-prep); the
    person steers it over MCP (steer_job, edit_rule), and the runner hands the rules in use to every run."""
    kind = JobPractice
    inside = CallRecords
    public = True
    body = {"job": "Prep this call", "role": "meetings", "base": text_file("practices/prep-this-call.md"), "version": "v1",
            "last_change": "Vexa's default, from Calls"}
