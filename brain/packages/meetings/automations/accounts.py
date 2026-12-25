from base import About
from jobs import MakeAgentJob
from pkg import Automation, answer, copy, do, every, exists, fact, fact_on, now, own_identity
from ..connections.services import VexaMeetings
from ..setup.groups import VexaCalls
from ..setup.keys import PAST_PEOPLE, VEXA_USER


class VexaUserFromConnect(Automation):
    """the broker's connect fact makes the VexaUser record, once, in the Person's own accounts, and links it About the Person
    (as the identity every person's Grant names: FirstGrant's automation). Each connect is a new Grant, so each sets connected_at.
    The fact carries no time, and the Grant itself is not this identity's to read: the time is when this runs, right after the fact"""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type == "grant.connected", exists(fact.body.person),
            exists(fact.body.grant), exists(fact.body.account)]
    steps = [do.create(in_={"account": "accounts", "of": copy(fact.body.person), "grant": VexaMeetings},
                       key=VEXA_USER(copy(fact.body.account)),
                       body={"kind": "VexaUser", "vexa_user": copy(fact.body.account), "person": copy(fact.body.person)}),
             do.set_field(on=VEXA_USER(copy(fact.body.account)), field="connected_at", value=now()),
             do.link(src=VEXA_USER(copy(fact.body.account)),
                     dst=VEXA_USER(copy(fact.body.account), via="person", by=own_identity()), kind=About)]
    interval = 86400


class VexaUserFromAccount(Automation):
    """every hour, each person whose live Grant on vexa-meetings names this identity gets the VexaUser record VexaUserFromConnect
    makes, when their connect fact never made it: their own Vexa user id, asked as them (account: GET /auth/me, the user_id the
    connect call answers too), at the same key, in their own accounts, About them. A VexaUser already there writes nothing, but
    one with no connected_at gets the time of this run: later than its Grant, never earlier. The Person is the slot's own ({copy: node}): the worker files only there (a for_each {kind: Person, grant} schedule), after it
    found that person again with their Grant good"""
    scope = VexaCalls
    trigger = every(3600, for_each={"kind": "Person", "grant": VexaMeetings})
    steps = [do.request(connection=VexaMeetings, call="account", as_={"copy": "node"}),
             do.create(in_={"account": "accounts", "of": {"copy": "node"}, "grant": VexaMeetings},
                       key=VEXA_USER(copy(answer.user_id)),
                       body={"kind": "VexaUser", "vexa_user": copy(answer.user_id), "person": {"copy": "node"}}),
             do.link(src=VEXA_USER(copy(answer.user_id)),
                     dst=VEXA_USER(copy(answer.user_id), via="person", by=own_identity()), kind=About),
             do.require(on=VEXA_USER(copy(answer.user_id)), field="connected_at", value=None),
             do.set_field(on=VEXA_USER(copy(answer.user_id)), field="connected_at", value=now())]
    interval = 3600


class PastCallsPeopleJob(Automation):
    """every hour, each person whose live Grant on vexa-meetings names this identity gets one "Link my past calls' people" job,
    in their own Meetings, About them: their agent follows Calls' practice of that name over their calls that ended before each
    call got a "Link this call's people" job of its own (which adds a call's unmatched people and links them to their Company).
    Keyed vexa_past_people_v030:<their Person>: one a person, once; a later round writes nothing. The Person is the slot's own
    ({copy: node}), so the worker files only there (a for_each {kind: Person, grant} schedule)."""
    scope = VexaCalls
    trigger = every(3600, for_each={"kind": "Person", "grant": "vexa-meetings"})
    steps = [do.use(MakeAgentJob, title="Link my past calls' people", practice="Person", role="meetings", about={"copy": "node"}, handle=None, link=None,
                    in_={"account": "meetings", "of": {"copy": "node"}, "grant": "vexa-meetings"}, key=PAST_PEOPLE({"copy": "node"})),
             do.link(src=PAST_PEOPLE({"copy": "node"}), dst={"copy": "node"}, kind=About)]
    interval = 3600
