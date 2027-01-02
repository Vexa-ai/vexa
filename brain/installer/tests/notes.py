"""A small Package made for these tests: people write a memo, keep it or send it."""
from installer import Refused
from installer.read.classes import Word
from installer.read.package import read
from installer import install

WORDS = """from installer.words import (Collection, Field, Flow, Group, Kind, Link, Move, Package, Ref, Relation, Stage,
                             Tool, arg, do, steps)

package = Package("Notes", "1.0.0")
"""

MEMO = """
class About(Link):
    '''What a memo is about'''
    code = 401

class Note(Flow):
    '''From a draft to a memo that everybody got'''
    draft = Stage("active", start=True)
    kept = Stage("resting")
    sent = Stage("final")
    keep = Move(frm="draft", to="kept")
    reopen = Move(frm="kept", to="draft")
    send = Move(frm=["draft", "kept"], to="sent")

class Memo(Kind):
    '''A short note to the whole Group'''
    line = Field(max=80, required=True)
    due = Field(time="day")
    about = Relation(Memo, via=About)
    flow = Note
"""

ADD_MEMO = """
class AddMemo(Tool):
    '''Adds a memo'''
    line = Field(max=80, required=True)
    due = Field(time="day")
    about = Ref(Memo)
    steps = [do.make(body={"kind": Memo, "line": arg.line, "due": arg.due, "stage": "draft"}, save_as="memo"),
             do.link(About, src=steps.memo.id, dst=arg.about)]
"""

PLACES = """
class Memos(Collection):
    name = "All memos"
"""

WHOLE = WORDS + MEMO + ADD_MEMO + PLACES


def nodes_of(text, **pages):
    """{name: Node} of a Package whose package.py says this. `pages`: its files in pages/, by their names without .html"""
    files = {"pages/%s.html" % name: page for name, page in pages.items()}
    return {node["name"]: node for node in install.nodes_of(read({"package.py": text, **files}))}


def is_taken(look):
    """whether `look` lets it pass: what is wrong is refused, never answered"""
    try: look()
    except Refused: return False
    return True


A_WORD = Word("Tool", "Example", {}, "", "package.py", 1)              # what a mistake in an example is said to be in
