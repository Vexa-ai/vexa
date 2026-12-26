from pkg import Field, Node, Ref, Tool, arg, do


class NextStepForUs(Tool):
    """Say the next best step with a record (a Person, a Company) after a call, for your group only: what to do and why now, as a
    GroupNote About the record with sort next_step. A newer one is read over an older one. Someone who sees the
    record but is not in your group never sees it."""
    record = Ref(Node, required=True, note="the id of the record it is about")
    text = Field(max=2000, required=True, note="one or two sentences: what to do and why now")
    learned_from = Field(max=500, required=True, note="the call's Meeting id")
    call = Field(max=120, required=True, note="the call's title, as its page shows it")
    steps = [do.create(as_="note", body={"kind": "GroupNote", "text": arg.text, "learned_from": arg.learned_from, "sort": "next_step",
                                         "call": arg.call}),
             do.link(About, frm="note", to=arg.record)]   # About is declared in package.py, read with this file  # noqa: F821
