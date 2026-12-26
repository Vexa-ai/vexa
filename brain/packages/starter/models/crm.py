"""People, companies and deals."""
from base import Named, ThePerson
from pkg import Access, Field, Flow, Move, Stage


class Company(Named):
    """A company."""
    domain = Field(max=200, note="its web domain, such as example.com")
    access = Access(see=ThePerson, change=ThePerson)


class Person(Named):
    """A person you know or met."""
    email = Field(max=254)
    title = Field(max=200, note="their job title")
    access = Access(see=ThePerson, change=ThePerson)


class Pipeline(Flow):
    """A deal from the first talk to its end."""
    open = Stage("active", start=True)
    won = Stage("final")
    lost = Stage("final")
    win = Move(frm="open", to="won")
    lose = Move(frm="open", to="lost")


class Deal(Named):
    """A possible sale to a company."""
    amount = Field(max=40, note="a number as text, such as 12000")
    currency = Field(max=3, note="three letters, such as EUR")
    next_step = Field(max=500)
    flow = Pipeline
    access = Access(see=ThePerson, change=ThePerson)
