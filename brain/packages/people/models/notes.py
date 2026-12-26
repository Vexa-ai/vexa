from base import TheGroup, ThePerson
from pkg import Access, Field, Node


class PrivateNote(Node):
    """A note on a person only its writer sees: written in the app, About the person."""
    text = Field(max=2000, required=True)
    at = Field(max=40, note="when it was written, RFC 3339")

    access = Access(see=ThePerson, change=ThePerson)


class Picture(Node):
    """A photo or logo, kept here as a small copy (keep_picture): the app draws its own pictures, so opening a page asks no other
    site for one. The core serves it at /v1/bytes/<its id>, to whoever may see it."""
    name = Field(max=120, required=True, note="whose it is: Photo of Ruth Ames")
    content = Field(max=60000, required=True, note="the picture, base64")
    encoding = Field(values=["base64"], required=True)
    content_type = Field(values=["image/png", "image/jpeg", "image/webp"], required=True)
    source = Field(max=500, required=True, note="the public page or address it came from, https")

    access = Access(see=TheGroup, change=TheGroup)


class AccountNote(Node):
    """What one group learned about a Person or Company it shares with other groups, kept to that group: a record About the
    account, owned by the writer's group. Those who see the account but not the note never see it. A group may later lift its
    statement into a learned fact on the account, citing the note; the note stays."""
    text = Field(max=2000, required=True, note="one plain statement")
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page: its id or link")
    at = Field(max=40, note="when it was said or written, ISO date or time; none: the note's own time")
    sort = Field(values=["next_step", ""], note="next_step: the next best step after a call (next_step), drawn under Next step, not with the notes")
    call = Field(max=120, note="for a next step: the call's title, as its page shows it")

    access = Access(see=TheGroup, change=TheGroup)


class NamedSource(Node):
    """Where what we know came from, as a record with a name, so a line says "Northgate Data's team page" and not an address. tier says who may
    see where it is from: public, a page anyone can open; private, a call, an email, a file or anything said to us. What rests on a
    private source is the group's own: write it with note_about or learned_about, never learned_for_all, which everyone the record is shared with sees."""
    name = Field(max=120, required=True, note="what a person would call it: Northgate Data's team page")
    tier = Field(values=["public", "private"], required=True, note="public: a page anyone can open; private: anything else")
    sort = Field(values=["site", "press", "filing", "linkedin", "talk", "directory", "call", "email", "file", "other"], required=True)
    where = Field(max=500, required=True, note="its https address, or the id of the call")
    seen_at = Field(max=40, required=True, note="when it was read, ISO date")
    interval = Field(integer=True, min=0, note="seconds between re-reads: "
                                               "a record's section citing it is stale once it was read longer ago; 0 or none: never stale")

    access = Access(see=TheGroup, change=TheGroup)
