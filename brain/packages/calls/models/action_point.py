from base import About, Owes, TheGroup
from people import Person
from .meeting import Meeting
from pkg import Access, Field, Node, Relation
from .flows import action


class ActionPoint(Node):
    """Something a call agreed someone would do: what, who said they would (as said in the call), the second of the call it was
    agreed at, and by when. About its Meeting."""
    flow = action
    title = Field(max=300, required=True, note="what is to be done, in one line")
    owner_name = Field(max=120, note="who does it, by the name heard in the call; drawn only while no Person owes it")
    owner = Relation(Person, via=Owes)
    said_at = Field(max=20, note="the second of the call it was agreed at")
    quote = Field(max=400, note="the words said at that moment, as the transcript has them")
    meeting = Relation(Meeting, via=About)

    # a shared plan splits into what we owe and what they owe, and each side owes it by a date (due: the Flow action's own)
    side = Field(values=["ours", "theirs", ""], note="ours: someone in our group owes it; theirs: someone outside it; set from the owner")

    access = Access(see=TheGroup, change=TheGroup)
