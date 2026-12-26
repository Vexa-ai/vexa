from base import About, Filed
from pkg import Field, Node, Ref, Tool, arg, do


class AddPublicSource(Tool):
    """Name a public source: a page anyone can open. Find it first, by its address, so each is named once. Then give its id as
    learned_from (learned_about, note_about, learned_for_all): the line shows its name, and Public."""
    name = Field(max=120, required=True, note="what a person would call it: Northgate Data's team page")
    sort = Field(values=["site", "press", "filing", "linkedin", "talk", "directory", "other"], required=True)
    where = Field(max=500, required=True, note="its https address")
    seen_at = Field(max=40, required=True, note="when you read it, ISO date")
    steps = [do.create(as_="source", body={"kind": "NamedSource", "name": arg.name, "tier": "public", "sort": arg.sort, "where": arg.where, "seen_at": arg.seen_at}),
             do.link(Filed, frm="source", to={"$account": "people"})]


class AddPrivateSource(Tool):
    """Name a private source: a call, an email, a file, anything not open to all. It is filed in your own People (your account's records), so
    your account's group sees its name, and no one outside it. Then give its id as learned_from of note_about or learned_about, never of learned_for_all: what rests on it is not for those the record
    is shared with."""
    name = Field(max=120, required=True, note="what a person would call it: Ruth's email on ovens")
    sort = Field(values=["call", "email", "file", "other"], required=True)
    where = Field(max=500, required=True, note="the id of the call, or the email's or file's address")
    seen_at = Field(max=40, required=True, note="when you read it, ISO date")
    steps = [do.create(as_="source", body={"kind": "NamedSource", "name": arg.name, "tier": "private", "sort": arg.sort, "where": arg.where, "seen_at": arg.seen_at}),
             do.link(Filed, frm="source", to={"$account": "people"})]


class NoteAbout(Tool):
    """Write down one thing learned about a Person or Company as your group's own note, filed in your own People (your account's records): your
    account's group sees it, and only it, even when the account is shared with other groups. learned_about, Base's, also keeps a note to your group; use learned_for_all only for what every
    group that sees the account should see, since a fact cannot be taken back from a reader."""
    record = Ref(Node, required=True, note="the id of the Person or Company it is about")
    text = Field(max=2000, required=True, note="one plain statement")
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page: its id or link")
    at = Field(max=40, required=True, note="when it was said or written, ISO date or time")
    steps = [do.create(as_="note", body={"kind": "AccountNote", "text": arg.text, "learned_from": arg.learned_from, "at": arg.at}),
             do.link(About, frm="note", to=arg.record),
             do.link(Filed, frm="note", to={"$account": "people"})]
