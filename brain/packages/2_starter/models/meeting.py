"""Meetings and what was said in them."""
from base import Named, ThePerson
from pkg import Access, Field, List, Shape


class Line(Shape):
    """One thing somebody said."""
    speaker = Field(max=200)
    at = Field(max=40, note="when it was said: ISO 8601 with its zone")
    text = Field(max=8000, required=True)


class Meeting(Named):
    """One meeting, with its transcript."""
    platform = Field(max=40, required=True, note="google_meet, zoom or teams")
    native_id = Field(max=200, required=True, note="the platform's own meeting id")
    status = Field(max=40)
    started_at = Field(max=40, note="ISO 8601 with its zone")
    ended_at = Field(max=40, note="ISO 8601 with its zone")
    lines = List(Line, note="the transcript, oldest line first")
    access = Access(see=ThePerson, change=ThePerson)
