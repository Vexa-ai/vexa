"""A candidate and their stages."""
from base import About, ThePerson
from people import Person
from pkg import Access, Field, Flow, Move, Node, Relation, Stage


class hiring(Flow):
    """A candidate from the first contact: screened, interviewed, offered, and hired or declined."""
    applied = Stage("active", start=True)
    screen = Stage("active")
    interview = Stage("active")
    offer = Stage("active")
    hired = Stage("final")
    declined = Stage("final")
    screen_them = Move(frm="applied", to="screen")
    invite = Move(frm="screen", to="interview")
    offer_them = Move(frm="interview", to="offer")
    hire = Move(frm="offer", to="hired")
    decline = Move(frm=["applied", "screen", "interview", "offer"], to="declined")


class Candidate(Node):
    """Someone who may join: the role, where they come from, and when they are next interviewed. Seen only by the person who
    keeps the record."""
    flow = hiring
    name = Field(max=120, required=True)
    role = Field(max=120, note="the role they are considered for")
    source = Field(max=80, note="where they came from: a referral, a post, a search")
    next_interview_at = Field(max=40, note="when the next interview is, as an ISO time with its zone; empty when none is planned")
    person = Relation(Person, via=About)
    access = Access(see=ThePerson, change=ThePerson)
