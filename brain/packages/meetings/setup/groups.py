from pkg import Collection, Group


class MeetingsWriters(Group):
    key = "meetings:group"
    name = "Meetings"
    text = "The meetings identity. Its members are the operator (who made it) and the run_as identities of the Meetings automations; no customer is a member. Its key space holds vexa_meeting:<meeting-api id>, one Meeting per meeting."


class ServiceAccounts(Group):
    key = "base:service-accounts-group"
    name = "Vexa users"
    text = "Meetings' Group (made as Base's). Its key space holds account_by_vexa_user:<vexa user>, one VexaUser record per Vexa user, written by the vexa-user-from-connect automation from the broker's connect fact, and by the vexa-user-from-account automation for a live Grant that has none. Its one member is that automation's identity. No customer, no other identity and not the operator is a member. It holds nothing else."


class VexaCalls(Collection):              # the hook automations' scope: the vexa-meetings Connection is filed here
    key = "meetings:scope"


# ── The hourly sweep: a call whose meeting.completed hook never landed stays "active", so RecapFromHook never fires.
#    Each Vexa user's own list is read as the Person who connected it, one VexaBot row per call (a per_person mapping:
#    a mapped fact may be filed in that Person's account). A row Vexa calls completed while its Meeting still reads active
#    completes the Meeting and files the same recap job, at the same key, so a call never gets two ─────────────────────────
class VexaBots(Collection):               # the sweep's rows: Meetings' own, which its identity may change
    key = "meetings:bots"


class PastCalls(Collection):              # the history sweep's rows: Meetings' own, which its identity may change
    key = "meetings:past"


class MeetingsRoles(Collection): pass    # the agent role this package files jobs for
