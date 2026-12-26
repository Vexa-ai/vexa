"""Sample · the package pkg's tests install on Base and Shell: one Type with shapes and a strict Meta, one View with sections,
one Tool. A story is a numbered record with the words it came from, its rules, and the checks that make it true."""
from pkg import Field, Shape, List, Access, Tool, View, each, it, at, view, ui, do, arg, Package
from base import Named, TheGroup, ThePerson


# ── Shape ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
class Said(Shape):
    """Words that ruled it, verbatim."""
    text = Field(max=1200, required=True)
    on = Field(max=10, required=True, note="the day it was said, YYYY-MM-DD")
    where = Field(max=120, note="the chat or meeting it was said in")


class Done(Shape):
    """One line of the definition of done: what must hold, and the check that fails when it does not."""
    when = Field(max=300, required=True)
    check = Field(max=300, required=True, note="the test, gate or count that fails when it does not hold")


class Story(Named):
    """A numbered record: the words it came from, its rules, and the checks that make it true."""
    number = Field(max=8, required=True, note="P<n>, one number for life")
    name = Field(max=80, required=True, note="the rule in one line")
    state = Field(values=["proposed", "ruled", "suspended", "retired"], required=True)
    words = List(Said, required=True, note="the words that ruled it, newest last")
    rules = Field(max=800, many=True, required=True, note="the numbered points, one each")
    done = List(Done, note="the definition of done; every row names its check")
    refines = Field(max=8, many=True, note="the story numbers it refines")

    # ── Access: the group reads every story; only the person who holds it changes it
    access = Access(see=TheGroup, change=ThePerson)

    class Meta:
        strict = True


# ── View: one read of a story, drawn for people and served to agents ─────────────────────────────────────────────────────
class StoryView(View):
    on = Story
    rules = each(it.rules, text=str(at))
    done = each(it.done, who=str(at.when), text=str(at.check))
    words = each(it.words, who=str(at.on), text=str(at.text))
    page = ui.frame(eyebrow=it.number, title=it.name, kids=[
        ui.kv(rows=[{"label": "State", "value": it.state}, {"label": "About", "value": it.about}]),
        ui.section(title="Rules", kids=[ui.thread(items=view.rules, empty="None")]),
        ui.section(title="Done", kids=[ui.thread(items=view.done, empty="None")]),
        ui.section(title="Words", kids=[ui.thread(items=view.words, empty="None")]),
    ])


# ── Tools ────────────────────────────────────────────────────────────────────────────────────────────────────
class ProposeStory(Tool):
    """Propose a story: its number, its name, the words that asked for it, and its rules. It starts proposed."""
    on = Story
    number = Field(max=8, required=True)
    name = Field(max=80, required=True)
    words = Field(shape={}, many=True, required=True, note="[{text, on, where}]: the words, verbatim")
    rules = Field(max=800, many=True, required=True)
    steps = [do.create(as_="story", body={"kind": "Story", "number": arg.number, "name": arg.name, "state": "proposed",
                                           "words": arg.words, "rules": arg.rules})]


package = Package(
    "Sample", "1.0.0",
    uses={"Base": "^1.0", "Shell": "^2.0"},
)
