from pkg import Act, Audience


# ── Access · who sees and changes ──────────────────────────────────────────────────────────────────────────────────────
# Narrow to wide. A Type names one to see and one to change; change is never wider than see, and a layer only narrows.
class ThePerson(Audience):
    text = "the person"
    rank = 1


class TheGroup(Audience):
    text = "the group"
    rank = 2


class SharedWith(Audience):
    text = "whoever it is shared with"
    rank = 3
    changes = False


class Everyone(Audience):
    text = "everyone"
    rank = 4
    changes = False
    holder = "all"


# ── Behaviour · what needs whom ────────────────────────────────────────────────────────────────────────────────────────
# The acts with consequences outside the brain, each approved by whoever owns what it goes through. A layer may make an act
# need more, never less. A Flow move that needs an act is made by a person: its approval is the core's confirm
# record, bound to the revision and its sha256; no tool makes it.
class Erase(Act):
    needs = "owner"


class Send(Act):
    needs = "owner"


class Spend(Act):
    needs = "owner"


class Publish(Act):
    needs = "owner"
