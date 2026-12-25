from pkg import Automation, copy, do, every, exists, fact, fact_on, record
from ..connections.call_ended import PastCallRows
from ..connections.services import VexaMeetings
from ..setup.groups import PastCalls
from ..setup.keys import MEETING
from ..tools.templates import FileParticipants, FileRecap


class HistoryUnderYes(Automation):
    """every hour, each person's yes (every person whose live vexa-meetings Grant names Meetings): their own list, read as them,
    two pages of 20 from where the last hour stopped, so at most 40 calls a person an hour; the rows carry the yes (`on`)"""
    scope = PastCalls
    trigger = every(3600, for_each={"kind": "AgentReadsMyCalls", "grant": VexaMeetings})
    steps = [do.require(on="record", field="kind", value="AgentReadsMyCalls"),
             do.request(connection=VexaMeetings, call="meetings.list", args={"limit": 20}, as_={"copy": "trigger.person"},
                        on="record", mapping=PastCallRows)]
    interval = 3600


class RecapFromHistory(Automation):
    """a past call with lines, read under a yes that still stands, whose Meeting is completed: the waiting recap job RecapFromHook
    makes, at the same key (so a call never gets two), in the person's own Meetings, About the call. A call still going is left to
    RecapFromHook and RecapFromSweep, which file the same job when it ends"""
    scope = PastCalls
    trigger = fact_on(kind="PastCall", fact_kind="mapped")
    when = [exists(fact.fields.person), exists(fact.fields.on), fact.fields.segments > 0]
    steps = [do.require(on=copy(fact.fields.on), field="kind", value="AgentReadsMyCalls"),    # the yes, again now: an ended one is absent
             do.require(on=MEETING(copy(record.vexa_id)), field="status", value="completed"),
             do.use(FileRecap)]
    interval = 3600


class ParticipantsFromHistory(Automation):
    """a past call read under a yes that still stands, whose Meeting is completed: its participants onto its Meeting and its one
    "Link this call's people" job, as ParticipantsFromSweep gives a call among the person's 20 latest (FileParticipants: the same
    people_job guard, the same vexa_people:<id> key), so a call older than the hourly sweep's 20 gets them too, and one that both
    sweeps read gets one job. The history sweep's pager walks the person's whole list (the service keeps a rolling 30 days of
    calls), 40 an hour from where it stopped and round again from the newest, so every completed call of those 30 days is reached
    within a few hours of the yes and read again on each round; a call whose answer failed is asked again then, and one already
    filed writes nothing (the guard). A call still going is left to ParticipantsFromSweep, which files them when it ends"""
    scope = PastCalls
    trigger = fact_on(kind="PastCall", fact_kind="mapped")
    when = [exists(fact.fields.person), exists(fact.fields.on), exists(fact.fields.platform), exists(fact.fields.native_meeting_id)]
    steps = [do.require(on=copy(fact.fields.on), field="kind", value="AgentReadsMyCalls"),    # the yes, again now: an ended one is absent
             do.require(on=MEETING(copy(record.vexa_id)), field="status", value="completed"),
             do.use(FileParticipants)]
    interval = 3600
