from base import TheGroup
from pkg import Access, Field, Node


# ── Auth: which Person a Vexa user is ────────────────────────────────────────────────────────────────────────────────────
class VexaUser(Node):
    """Which Person a Vexa user id is: one record per Vexa user at account_by_vexa_user:<user id> in the Vexa users group's key
    space, filed in the Person's own accounts, About that Person. Written once, from the broker's connect fact or, when that never
    made it, by the hourly VexaUserFromAccount (the same record); only connected_at is written again, at each new connect."""
    vexa_user = Field(max=80, required=True, note="the Vexa user id")
    person = Field(max=40, required=True, note="the id of the Person who connected it")
    connected_at = Field(max=40, note="when the Person's Grant took effect, never earlier: a call that began before it is not filed by the hourly look")

    access = Access(see=TheGroup, change=TheGroup)
