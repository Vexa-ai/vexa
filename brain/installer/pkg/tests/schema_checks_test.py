"""The five schema checks (pkg/schema/checks.py), the ceilings beside the packages (ceilings.py), and that both are a signal only:
no compiled record changes, no brain is asked, nothing is refused.

    python3 installer/pkg/tests/schema_checks_test.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES                                       # noqa: E402
from pkg import schema                                                   # noqa: E402
from pkg.compiler import compile_package                                 # noqa: E402
from pkg.disk import from_disk                                           # noqa: E402
from pkg.schema.checks import CHECKS, findings                           # noqa: E402
from pkg.schema.ceilings import lowered                                  # noqa: E402
from pkg.send import Change                                              # noqa: E402

SOURCE = '''"""Sample: a book, who lent it, and the loan."""
from pkg import Field, List, Node, Package, Ref, Relation, Shape, Tool, arg, do
from base import About


class Line(Shape):
    """A line of the loan."""
    remark = Field(max=80)


class Book(Node):
    """A book."""
    name = Field(max=80)
    # BOOK

    class Meta:
        title = ["name"]
        # META


class Loan(Node):
    """A book lent."""
    book = Relation("Book", via=About)
    # LOAN

    class Meta:
        strict = True
        # LOANMETA


class Lend(Tool):
    """Lend a book."""
    book = Ref(Book, required=True)
    steps = [do.create(as_="loan", body={"kind": "Loan"})]  # STEPS


package = Package("Sample", "1.0.0", uses={"Base": "^1.0"})
'''
LINKED = ('steps = [do.create(as_="loan", body={"kind": "Loan"})]',
          'steps = [do.create(as_="loan", body={"kind": "Loan"}), do.link(Loan.book, frm="loan", to=arg.book)]')
disk = from_disk(PACKAGES)


def source(book="", meta="", loan="", loanmeta="", swap=("", "")):
    text = SOURCE.replace("# BOOK", book).replace("# META", meta).replace("# LOANMETA", loanmeta).replace("# LOAN", loan)
    return text.replace(*swap) if swap[0] else text


def compiled(**said):
    text = source(**said).encode()
    files_of = lambda name: {"package.py": text} if name == "sample" else disk(name)
    return files_of, compile_package(files_of, "sample")


def found(check, **said):
    files_of, parts = compiled(**said)
    return findings(files_of, "sample", schema.bodies_of(parts))[check]


class Text(unittest.TestCase):
    def test_a_text_field_says_why_it_is_text(self):
        self.assertEqual(found("text", book="story = Field(max=900)"), ["Book.story"])
        for reason in ("source", "written"):
            self.assertEqual(found("text", book='story = Field(max=900, text="%s")' % reason), [])

    def test_a_reason_nobody_can_compute_is_short(self):
        self.assertEqual(found("text", book='story = Field(max=300, text="why")'), [])
        self.assertEqual(found("text", book='story = Field(max=301, text="why")'), ["Book.story"])
        self.assertEqual(found("text", book='story = Field(text="why")'), ["Book.story"])

    def test_another_word_is_no_reason(self):
        self.assertEqual(found("text", book='story = Field(max=80, text="because")'), ["Book.story"])

    def test_what_is_not_text(self):
        self.assertEqual(found("text", book='''pages = Field(integer=True)
    cover = Field(values=["hard", "soft"])
    printed_at = Field(max=40)
    bought = Field(max=40, note="the day, YYYY-MM-DD")
    code = Field(max=20, pattern="^[0-9]+$")
    shop_id = Field(max=20)
    seller = Field(max=20, note="the shop's own id of who sold it")'''), [])

    def test_inside_a_list(self):
        self.assertEqual(found("text", book="lines = List(Line)"), ["Book.lines.remark"])


class OnAFlow(unittest.TestCase):
    """a field that a Flow gives the Types on it is judged as any other, and its reason is in no record"""
    def flow(self, said):
        """Loan on a Flow of its own: a text, a closed list, and the stage and the due that every Flow adds"""
        return ("class Loan(Node):", '''class lending(Flow):
    """A loan, from asked to back."""
    asked = Stage("active", start=True)
    back = Stage("final")
    remark = Field(max=400, edit=["asked"]%s)
    how = Field(values=["home", "here"], edit=["asked"])
    give_back = Move(frm="asked", to="back")


class Loan(Node):''' % said)

    def compiled(self, said):
        text = source(loan="flow = lending", swap=self.flow(said)).replace("import Field,", "import Field, Flow, Move, Stage,")
        text = text.replace('{"kind": "Loan"}', '{"kind": "Loan", "stage": "asked"}').encode()
        files_of = lambda name: {"package.py": text} if name == "sample" else disk(name)
        parts = compile_package(files_of, "sample")
        return parts, findings(files_of, "sample", schema.bodies_of(parts))

    def test_its_text_gives_its_reason(self):
        plain, before = self.compiled("")
        said, after = self.compiled(', text="written"')
        self.assertEqual((before["text"], after["text"]), (["Loan.remark"], []))
        self.assertEqual({p for p in plain if plain[p] != said[p]}, {"package.py", "release.json"})

    def test_its_closed_list_is_listed_and_the_stage_and_the_due_are_not(self):
        found_ = self.compiled("")[1]
        self.assertEqual(found_["words"], ["Loan.how"])
        self.assertNotIn("due", str(found_))


class Link(unittest.TestCase):
    def test_a_ref(self):
        self.assertEqual(found("link", loan="other = Ref(Book)"), ["Loan.other"])

    def test_a_note_that_says_it_holds_an_id(self):
        for note in ("the id of the Book", "the book's id", "the record's id", "the ids of its Books"):
            self.assertEqual(found("link", loan='other = Field(max=40, note="%s")' % note), ["Loan.other"], note)

    def test_an_outside_id_is_a_key(self):
        self.assertEqual(found("link", loan='other = Field(max=40, note="the shop\'s order id")'), [])
        self.assertEqual(found("link", loan="shop_id = Field(max=40)"), [])
        self.assertEqual(found("link", loan="loan_id = Field(max=40)"), [])

    def test_a_name_beside_a_relation(self):
        for field in ("book_name", "book_id"):
            self.assertEqual(found("link", loan=field + " = Field(max=80)"), ["Loan." + field])
        self.assertEqual(found("link", loan="shelf_name = Field(max=80)"), [])

    def test_a_field_called_as_a_type_is(self):
        self.assertEqual(found("link", book="loan = Field(max=80)"), ["Book.loan"])

    def test_one_place_is_said_once(self):
        self.assertEqual(found("text", loan="book_name = Field(max=80)"), [])


class Needs(unittest.TestCase):
    def test_a_type_with_no_link(self):
        self.assertEqual(found("needs"), ["Book"])
        self.assertEqual(found("needs", meta='stands_alone = "a book is known by itself"'), [])

    def test_a_link_that_is_none_of_its_relations(self):
        self.assertEqual(found("needs", meta='requires = ["shelf"]'), ["Book requires shelf, which is no relation of it"])

    def test_a_tool_that_makes_it_without_the_link(self):
        needs = {"meta": 'stands_alone = "a book"', "loanmeta": 'requires = ["book"]'}
        self.assertEqual(found("needs", **needs), ["tool lend makes Loan without book"])
        self.assertEqual(found("needs", swap=LINKED, **needs), [])

    def test_a_tool_of_a_package_that_uses_it(self):
        text = source(loanmeta='requires = ["book"]').encode()
        lib = b'''"""Desk: lends."""
from pkg import Package, Tool, do


class LendAtTheDesk(Tool):
    """Lend at the desk."""
    steps = [do.create(as_="loan", body={"kind": "Loan"})]


package = Package("Desk", "1.0.0", uses={"Base": "^1.0", "Sample": "^1.0"})
'''
        files_of = lambda name: {"sample": {"package.py": text}, "desk": {"package.py": lib}}.get(name) or disk(name)
        bodies = schema.bodies_of(compile_package(files_of, "desk"))
        self.assertEqual(findings(files_of, "desk", bodies)["needs"], ["tool lend_at_the_desk makes Loan without book"])

    def test_a_link_from_an_input_that_may_be_left_out(self):
        files_of, parts = compiled(loanmeta='requires = ["book"]', meta='stands_alone = "a book"', swap=LINKED)
        bodies = schema.bodies_of(parts)
        tool = next(b for b in bodies if b["kind"] == "Tool")
        tool["input_schema"]["required"] = []
        self.assertEqual(findings(files_of, "sample", bodies)["needs"], ["tool lend makes Loan without book"])


class Next(unittest.TestCase):
    def test_a_stored_next_step(self):
        for name in ("next", "state", "waits_on", "last_change"):
            self.assertEqual(found("next", book=name + " = Field(max=80)"), ["Book." + name])
        self.assertEqual(found("next", book="next_door = Field(max=80)"), [])


class Words(unittest.TestCase):
    def test_every_closed_list_is_listed_and_none_judged(self):
        self.assertEqual(found("words", book='cover = Field(values=["hard", "soft"])\n    lent = Field(values=[True, False])'), ["Book.cover"])


class NothingElseChanges(unittest.TestCase):
    PLAIN = dict(book="story = Field(max=200)\n    lines = List(Line)", loan="other = Field(max=20)")
    SAID = dict(book='story = Field(max=200, text="why")\n    lines = List(Line, text="written")', loan='other = Field(max=20, text="source")',
                meta='stands_alone = "a book"', loanmeta='requires = ["book"]')

    def test_what_is_said_is_in_no_compiled_record(self):
        plain, said = compiled(**self.PLAIN)[1], compiled(**self.SAID)[1]
        self.assertEqual({p for p in plain if plain[p] != said.get(p)} | set(said) - set(plain), {"package.py", "release.json"})
        before, after = (json.loads(parts["release.json"]) for parts in (plain, said))
        differ = {key for key in before if before[key] != after[key]}
        self.assertEqual(differ, {"parts", "digest"})                    # the source is a part of the release, so its hash is another
        self.assertEqual([p for p, q in zip(before["parts"], after["parts"]) if p != q][0]["path"], "package.py")

    def test_the_checks_leave_the_records_as_they_are(self):
        files_of, parts = compiled(**self.SAID)
        before = dict(parts)
        schema.signal(files_of, "sample", schema.bodies_of(parts), {})
        self.assertEqual(parts, before)
        self.assertEqual(compile_package(files_of, "sample"), before)


class Signal(unittest.TestCase):
    def test_above_the_ceiling_names_what_is_new(self):
        files_of, parts = compiled(book="story = Field(max=900)\n    tale = Field(max=900)")
        bodies = schema.bodies_of(parts)
        held = {"sample": {"text": ["Book.story"], "needs": ["Book"]}}
        field = schema.signal(files_of, "sample", bodies, held)
        self.assertEqual(field["above"], {"text": ["Book.tale"]})
        self.assertIn("above the ceiling: text Book.tale", schema.said("sample", field))
        held["sample"]["text"].append("Book.gone")                       # as many as allowed: within
        self.assertEqual(schema.signal(files_of, "sample", bodies, held)["above"], {})

    def test_no_file_no_ceiling_and_a_new_package_starts_at_none(self):
        files_of, parts = compiled()
        bodies = schema.bodies_of(parts)
        self.assertNotIn("above", schema.signal(files_of, "sample", bodies, None))
        self.assertEqual(schema.signal(files_of, "sample", bodies, {})["above"], {"needs": ["Book"]})

    def test_a_ceiling_only_falls(self):
        now = {"sample": {"text": ["a", "c"]}, "new": {"text": ["d"]}}
        self.assertEqual(lowered(now, {"sample": {"text": ["a", "b"]}}), {"sample": {"text": ["a"]}, "new": {"text": ["d"]}})

    def test_a_ceilings_file_that_cannot_be_read_stops_nothing(self):
        files_of, parts = compiled()
        for text in ("{", "[1]", "[" * 200000, "\udcff"):
            with tempfile.TemporaryDirectory() as root:
                with open(os.path.join(root, "schema-ceilings.json"), "w", errors="surrogateescape") as f:
                    f.write(text)
                held = schema.ceilings_of([root])
                self.assertIn("cannot be read", schema.said("sample", schema.signal(files_of, "sample", schema.bodies_of(parts), held)))
                with self.assertRaises(SystemExit):
                    schema.every([root], ceilings=True)

    def test_a_check_that_fails_stops_nothing(self):
        field = schema.signal(lambda name: None, "sample", [], {})
        self.assertIn("error", field)
        self.assertIn("not checked", schema.said("sample", field))

    def test_an_install_says_one_line_where_the_folder_keeps_ceilings(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "sample"))
            with open(os.path.join(root, "sample", "package.py"), "w") as f:
                f.write(source(book="story = Field(max=900)"))
            parts = compile_package(from_disk(PACKAGES, root), "sample")
            change = Change("Sample", "1.0.0", tuple({"key": "", "body": body} for body in schema.bodies_of(parts)))
            self.assertEqual(list(schema.of_changes([change], [PACKAGES, root])), [])
            with open(os.path.join(root, "schema-ceilings.json"), "w") as f:
                json.dump({"sample": {"needs": ["Book"]}}, f)
            self.assertEqual(list(schema.of_changes([change], [PACKAGES, root])),
                             ["schema sample: text 1 · link 0 · needs 1 · next 0 · words 0 · above the ceiling: text Book.story"])


if __name__ == "__main__":
    unittest.main()
