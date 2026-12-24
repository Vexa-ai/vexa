"""A Tool's do.edit computes from the record it edits (core/api/toolfield.py): field("<f>") is {"$field": "<f>"}, an op tree is
written as a dict literal over field(...) and arg.x and passes through set and expect as it is, and check=<an op tree>, say="<words>"
compiles to the edit's first patch entry {check, say}. The compiled step is one the core accepts (toolsession.tool_step_problems),
and the tool is held until the live core runs computed values (tools.held, COMPUTED).

    PKG_PACKAGES=<packages> python3 installer/pkg/tests/edit_field_ops_test.py
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES, OPEN                              # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg import tools                                        # noqa: E402
sys.path.insert(0, os.path.join(OPEN, "core", "api"))
import toolsession                                           # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

real = from_disk(PACKAGES)
SECTIONS = '''"""Sections: a text record."""
from pkg import Field, Ref, Node, Access, Tool, do, arg, field, Package
from base import TheGroup


class Section(Node):
    """a section"""
    text = Field(max=4000)
    access = Access(see=TheGroup, change=TheGroup)


class EditSection(Tool):
    """Replace old_text with new_text in a section's text, when old_text occurs there exactly once."""
    section = Ref(Section, required=True)
    old_text = Field(max=4000, required=True)
    new_text = Field(max=4000, required=True)
    steps = [do.edit(on=arg.section,
                     set={"text": {"op": "replace", "args": [field("text"), arg.old_text, arg.new_text]}},
                     check={"op": "eq", "args": [{"op": "len", "args": [{"op": "split", "args": [field("text"), arg.old_text]}]}, 2]},
                     say="old_text must occur exactly once in the section")]

package = Package("Sections", "1.0.0", uses={"Base": "^1.0"})
'''


def files_of(name):
    return {"package.py": SECTIONS.encode()} if name == "sections" else real(name)
files_of.names = lambda: list(real.names()) + ["sections"]

built = compile_package(files_of, "sections")
tool = json.loads(built["tools/edit_section.json"])
step = tool["calls"][0]
F = {"$field": "text"}
check("1 the check is the first patch entry, with its words",
      step.get("patch") == [{"check": {"op": "eq", "args": [{"op": "len", "args": [{"op": "split", "args": [F, {"$in": "old_text"}]}]}, 2]},
                             "say": "old_text must occur exactly once in the section"}], step)
check("1 the set is the op tree over field() and the inputs", step.get("set") == {"text": {"op": "replace", "args": [F, {"$in": "old_text"}, {"$in": "new_text"}]}}, step)
check("1 the edit names the record and the revision the agent read", step["id"] == {"$in": "section"} and step["rev"] == {"$in": "rev"}, step)
check("1 the core accepts the compiled step", toolsession.tool_step_problems([step]) == [], toolsession.tool_step_problems([step]))
check("1 it is a computed edit", tools.computed(tool["calls"]) == [step])
_runs = tools.livecore.runs
tools.livecore.runs = lambda path, marker: False if (path, marker) == tools.COMPUTED else _runs(path, marker)
check("1 held while the live core runs no computed values", any("computes an edit" in w for w in tools.held(tool)), tools.held(tool))
tools.livecore.runs = _runs


def refused(src):
    try:
        compile_package(lambda n: {"package.py": src.encode()} if n == "sections" else real(n), "sections")
    except Exception as e:                                   # pkg.load.Refused
        return str(e)
    return None


bad_field = SECTIONS.replace('field("text"), arg.old_text, arg.new_text', 'field(arg.old_text), arg.old_text, arg.new_text')
check("2 field() of no literal name is refused", refused(bad_field) is not None and "field(" in refused(bad_field), refused(bad_field))
no_check = SECTIONS.replace('check={"op": "eq", "args": [{"op": "len", "args": [{"op": "split", "args": [field("text"), arg.old_text]}]}, 2]},\n', '')
check("2 say without check is refused", refused(no_check) is not None and "say" in refused(no_check), refused(no_check))
plain_check = SECTIONS.replace('check={"op": "eq", "args": [{"op": "len", "args": [{"op": "split", "args": [field("text"), arg.old_text]}]}, 2]}', 'check=True')
check("2 a check that is no op tree is refused", refused(plain_check) is not None, refused(plain_check))
dotted = SECTIONS.replace('field("text"), arg.old_text, arg.new_text', 'field("meta.text"), arg.old_text, arg.new_text')
check("2 a dotted field() is refused at compile", refused(dotted) is not None, refused(dotted))

print("edit_field_ops: " + ("ok" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
