"""Who sees and changes what a Package brings, and a link that nobody filled in."""
import unittest

from installer import Refused
from installer.read.package import read
from installer.to_nodes.declaration import declaration_nodes
from installer.to_nodes.names import Names
from installer.tests.notes import ADD_MEMO, MEMO, PLACES, WHOLE, WORDS, nodes_of


def get(path): return {"op": "get", "args": [path]}


class ToNodes(unittest.TestCase):
    def refused(self, text, reason="miswritten"):
        with self.assertRaises(Refused) as no: nodes_of(text)
        self.assertEqual(no.exception.reason, reason)

    def test_a_package_gives_nobody_a_right_on_what_it_brings(self):
        self.assertFalse([name for name, one in nodes_of(WHOLE).items() if "rights" in one])

    def test_what_automations_work_with_lies_in_the_group_where_they_have_a_right(self):
        """else each answer of a service ends as «not found»"""
        mapped = WORDS.replace("(Collection, ", "(Automation, Collection, Mapping, answer, every, node, own_identity, ") + MEMO + PLACES + """
class FromOutside(Mapping):
    each = answer.items
    key = "id"
    node = {"within": Memos, "kind": Memo, "match": "line"}
    fields = {"line": "line"}
"""
        reads = """
class Reads(Automation):
    '''Reads what is new'''
    scope = Memos
    trigger = every(3600, for_each={"kind": Memo})
    steps = [do.edit(node=node, fields={"line": "a"})]
"""
        group = """
class Writers(Group):
    text = "Where the Automations of Notes work"
    members = [own_identity()]
"""
        there = nodes_of(mapped + reads + group)
        self.assertEqual({name: one["rights"] for name, one in there.items() if "rights" in one},
                         {"group:notes/writers": [{"right": "change", "who": "@identity:automations:notes"}]})
        self.assertNotIn("links", there["group:notes/writers"])            # a Group lies in nothing
        self.assertEqual({name for name, one in there.items() if {"kind": "lies_in", "to": "@seed:group:notes/writers"} in one.get("links", ())},
                         {"collection:notes/memos", "mapping:notes/from-outside"})
        inside = nodes_of(mapped + reads.replace("    scope = Memos\n", "    scope = Memos\n    lies_in = Writers\n") + group)
        self.assertIn({"kind": "lies_in", "to": "@seed:group:notes/writers"}, inside["automation:notes/reads"]["links"])
        self.refused(mapped + reads.replace("    scope = Memos\n", "    scope = Memos\n    lies_in = Memos\n") + group)
        self.refused(mapped + group)                                       # without an Automation there is no such Account
        self.refused(mapped + reads + group.replace("    members = [own_identity()]\n", ""))

    def test_how_long_a_kind_keeps_is_read_from_no_setting_a_slip_could_empty(self):
        """What is older goes for good"""
        kept = '''
class Kept(Setting):
    \"\"\"So many days an ended memo stays.\"\"\"
    usual = 90
    least = 1
    risks = "deletes"
'''
        memo = WORDS.replace("(Collection,", "(Collection, Setting, setting,") + kept + MEMO + "    class Meta:\n        keep = {'ended_days': setting(Kept)}\n"
        self.assertEqual(nodes_of(memo)["kind:Memo"]["body"]["keep"], {"ended_days": {"setting": "notes.kept"}})
        for there, instead in (("    least = 1\n", ""), ('"deletes"', '"none"'), ('"deletes"\n', '"deletes"\n    own_value = True\n')): self.refused(memo.replace(there, instead))

    def test_a_kind_is_opened_to_no_tool_that_is_not_there(self):
        self.refused(WORDS + MEMO.replace("    flow = Note\n", "    flow = Note\n    class Meta:\n        written_by = ['add_memo']\n"))

    def test_the_brain_is_told_which_field_is_html(self):
        page = lambda text: text.replace("max=80, required=True", "max=80, required=True, html=True")
        self.assertIs(nodes_of(WORDS + page(MEMO))["kind:Memo"]["body"]["fields"]["line"]["html"], True)      # else it keeps one that loads from outside
        self.refused(WORDS + MEMO + page(ADD_MEMO))

    def test_a_link_to_nothing_is_not_made(self):
        step = nodes_of(WORDS + MEMO + ADD_MEMO)["tool:notes/add_memo"]["body"]["steps"][1]
        about = get("inputs.about")
        self.assertEqual(step, {"op": "link", "kind": "about", "src": get("steps.memo.id"), "dst": get("each.item"), "each": {"list": {"op": "compact", "args": [
            {"op": "if", "args": [{"op": "exists", "args": [about]}, [about], []]}]}}})

    def test_a_name_is_made_of_nothing_that_is_new_each_time(self):
        keyed = lambda *of: WORDS.replace("arg, do,", "arg, do, keyed,") + MEMO + ADD_MEMO.replace("save_as=", "key=keyed(%s), save_as=" % ", ".join(of))
        key = lambda *of: nodes_of(keyed(*of))["tool:notes/add_memo"]["body"]["steps"][0]["key"]
        self.assertEqual(key("arg.line"), {"inputs": ["line"]})
        self.assertEqual(key("'To all'", "arg.line"), {"op": "concat", "args": ["notes", ":", "To all", ":", get("inputs.line")]})
        self.refused(keyed("'To all'", "steps.memo.id"))                  # every one after the first would be that first one

    def test_a_number_is_a_part_of_a_name_as_a_text_is(self):
        """`concat` takes texts alone, and of a number it gives nothing: nothing would ever be made"""
        text = (WORDS.replace("arg, do,", "arg, concat, do, keyed,") + MEMO + ADD_MEMO).replace("    due = Field(time=\"day\")\n    about = Ref", "    at = Field(integer=True, required=True)\n    due = Field(time=\"day\")\n    about = Ref")
        named = lambda key: text.replace("save_as=", "key=%s, save_as=" % key)
        key = lambda said: nodes_of(named(said))["tool:notes/add_memo"]["body"]["steps"][0]["key"]
        self.assertEqual(key("keyed(arg.line, arg.at, 'agreed')"),
                         {"op": "concat", "args": ["notes", ":", get("inputs.line"), ":", {"op": "to_text", "args": [get("inputs.at")]}, ":", "agreed"]})
        self.assertEqual(key("keyed(arg.line, arg.at)"), {"inputs": ["line", "at"]})
        self.refused(named("concat(arg.line, arg.at)"))                    # written by hand it is told when the Package is read, and not to who presses

    def test_what_is_made_may_lie_in_two_places(self):
        two = PLACES + "\nclass Drafts(Collection):\n    name = 'Drafts'\n"
        there = nodes_of(WORDS + MEMO + two + ADD_MEMO.replace('save_as="memo"', 'within=[Memos, Drafts], save_as="memo"'))
        self.assertEqual(there["tool:notes/add_memo"]["body"]["steps"][0]["within"], ["@seed:collection:notes/memos", "@seed:collection:notes/drafts"])

    def test_an_edit_says_which_version_was_read(self):
        edit = "\nclass ChangeMemo(Tool):\n    '''Changes it'''\n    memo = Ref(Memo, required=True)\n    other = Ref(Memo, required=True)\n    steps = [%s]\n"
        by = lambda name: "do.edit(node=arg.%s, fields={'line': 'a'})" % name
        body = lambda *steps: nodes_of(WORDS + MEMO + edit % ", ".join(steps))["tool:notes/change_memo"]["body"]
        one, two = body(by("memo"), by("memo")), body(by("memo"), by("other"))
        self.assertEqual([step["rev"] for step in one["steps"]], [get("inputs.rev")] * 2)
        self.assertEqual([step["rev"] for step in two["steps"]], [get("inputs.memo_rev"), get("inputs.other_rev")])
        self.assertEqual(one["input_schema"]["required"], ["memo", "other", "rev"])
        self.refused(WORDS + MEMO + edit.replace("other", "rev") % by("memo"))
        self.assertIn("rev", nodes_of(WHOLE)["tool:notes/keep_note"]["body"]["input_schema"]["required"])

    def test_a_line_that_is_called_otherwise_is_the_same_node(self):
        """else what others tied to it is tied to one that has ended"""
        def lines(said, under="About"):
            return nodes_of(WORDS.replace("(Collection,", "(Collection, Outline, each,") + MEMO + ADD_MEMO + "\nclass Filed(Link):\n    core = ['in']\n"
                            "\nclass Lands(Outline):\n    lines = %r\n    under = %s\n    body = {'kind': Memo, 'line': each.name, 'stage': 'draft'}\n" % (said, under))
        first, then = lines("North\n  Finland [FI] = Suomi"), lines("The North [North]\n  Suomi [FI]")
        self.assertEqual({name for name in first if name.startswith("outline:")}, {"outline:notes/memo/north", "outline:notes/memo/fi"})
        self.assertEqual((set(first), then["outline:notes/memo/fi"]["body"]["line"]), (set(then), "Suomi"))
        self.assertEqual(then["outline:notes/memo/fi"]["links"], [{"kind": "in", "to": "@setup"}, {"kind": "about", "to": "@seed:outline:notes/memo/north"}])
        for wrong in ("North\nNorth", "North\n    Finland", "North\n\tFinland"):
            with self.subTest(wrong), self.assertRaises(Refused): lines(wrong)
        with self.assertRaises(Refused): lines("North\n  Finland", under="Filed")         # it would say who sees it

    def test_what_a_tool_makes_has_all_that_its_kind_requires(self):
        self.refused(WORDS + MEMO + ADD_MEMO.replace(', "stage": "draft"', ""))
        self.refused(WORDS + MEMO + ADD_MEMO.replace("max=80, required=True", "max=80"))

    def test_a_page_is_kept_as_it_is_written_and_says_its_links_by_name(self):
        page = '<shell-page kind="Memo">\n<shell-read name="others" link="About" kind="Memo"></shell-read>\n<p each="{others}" as="one">{one.line} beside {line}</p>\n</shell-page>\n'
        memos = '<shell-list-page kind="Memo" label="Memos" order="line"><shell-column field="line">Line</shell-column></shell-list-page>'
        text = WORDS + MEMO
        there = nodes_of(text, memo=page, memos=memos)
        self.assertEqual({name: there["type:Memo"]["body"][name] for name in ("page_html", "list_html", "page_links")}, {"page_html": page, "list_html": memos, "page_links": {"About": "about"}})
        self.assertEqual(there["contribution:notes/memos"]["body"]["part"], {"label": "Memos", "kind": "Memo", "columns": ["line"], "under": "notes", "order": "line"})
        table = '<shell-front><shell-read name="others" all="Memo"></shell-read><shell-table rows="{others}"><shell-column field="what"></shell-column></shell-table></shell-front>'
        there = nodes_of(text, memos=memos.replace("<shell-column", table + "<shell-column", 1))
        self.assertEqual(there["contribution:notes/memos"]["body"]["part"]["columns"], ["line"])      # those of a table in it are not the list's
        with self.assertRaises(Refused): nodes_of(text, memo=page, again=page)         # a Kind has one page
        with self.assertRaises(Refused): nodes_of(text, memo=page.replace("{line}", "{lnie}"))

    def test_a_part_goes_to_each_kind_it_is_on_and_waits_for_one_that_is_not_there(self):
        part = '<shell-page-part on="Task Company" rank="10"><shell-read name="memos" link="About" dir="in" kind="Memo"></shell-read>{memos.length}</shell-page-part>'
        there = nodes_of(WHOLE, on_others=part)
        for kind in ("Task", "Company"):
            self.assertEqual(there["contribution:notes/on-others/" + kind.lower()]["body"], {"kind": "Contribution", "slot": "section", "on": "type:" + kind, "package": "Notes",
                                                                                             "part": {"page_html": part, "page_links": {"About": "about"}, "rank": 10}})
        self.assertEqual(nodes_of(WHOLE, on_others=part.replace("Task Company", "start"))["contribution:notes/on-others/start"]["body"]["on"], "page:start")
        for wrong in (part.replace("Task", "Memo"), part.replace('kind="Memo"', 'kind="Company"'), part.replace(' rank="10"', "")):
            with self.subTest(wrong), self.assertRaises(Refused): nodes_of(WHOLE, on_others=wrong)

    def test_a_file_of_another_sort_goes_where_its_tag_says(self):
        piece = '<shell-piece name="memo" opens="Memo"><script>draw()</script></shell-piece>'
        self.assertEqual(nodes_of(WORDS + MEMO, piece_memo=piece)["contribution:notes/piece-memo"]["body"], {
            "kind": "Contribution", "slot": "piece", "on": "type:Memo", "package": "Notes", "part": {"name": "memo", "opens": "Memo", "html": piece}})

    def test_a_page_tells_nobody_else_what_is_on_it(self):
        text = WORDS + MEMO
        for tag in ("<script></script>", '<img src="https://away.example/{line}">', '<img src="//away.example">', '<img src="/{line}">', '<img srcset="/a.png, https://away.example/b.png">',
                    '<img src="https://away.example" src="/a.png">', '<p style="background: url(https://away.example)">', '<p style="color: {line}">', "<style>@import 'https://away.example';</style>",
                    "<svg><style><img src='https://away.example'></style></svg>", '<p onclick="go()">', '<a href="https://away.example/{line}">', '<a href="java&#115;cript:go()">', "<!--><img src='https://away.example'>-->",
                    '<shell-face name="a" image="https://away.example/a.png"></shell-face>', '<shell-face name="a" image="//away.example/a.png"></shell-face>', '<shell-face name="a" src="https://away.example/a.png"></shell-face>',
                    '<shell-section more="All" more_href="https://away.example/{line}"></shell-section>', '<shell-section more="All" more-href="https://away.example/{line}"></shell-section>'):
            with self.subTest(tag), self.assertRaises(Refused) as no: nodes_of(text, memo='<shell-page kind="Memo">%s</shell-page>' % tag)
            self.assertIn(no.exception.reason, ("unsafe", "miswritten"))
        nodes_of(text, memo='<shell-page kind="Memo"><a href="https://away.example">Away</a><img src="/a.png"><style>p { color: var(--ink) }</style></shell-page>')
        nodes_of(text, memo='<shell-page kind="Memo"><shell-section more="All" more_href="https://away.example"><shell-face name="a" image="/a.png"></shell-face><shell-face name="a" image="{line}"></shell-face></shell-section></shell-page>')

    def test_what_was_asked_for_with_a_job_stays_as_it_was(self):
        """Else a yes would cover what nobody was shown"""
        job = WORDS.replace("(Collection,", "(Collection, Declaration,") + """
class Errand(Kind):
    '''Something to be done'''
    stage = Field(values=["waiting", "done"], required=True)
    asked = Ref("ErrandAsked")

class ErrandAsked(Kind):
    '''What was asked for'''
    how = Field(max=80, required=True)
    class Meta:
        stays = %s

class Reached(Tool):
    '''Says how far it is'''
    on = Errand
    steps = []

class IsWork(Declaration):
    key = "work:errand"
    value = {"kind": "Errand", "waits": {"field": "stage", "value": "waiting", "ends": ["done"]}, "asked": {"field": "asked", "kind": "ErrandAsked"}, "title": "how", "how": "how", "about": "about",
             "tools": {"reached": "reached", "done": "reached", "failed": "reached", "put_down": "reached"}}
"""
        look = lambda stays: declaration_nodes(Names(read({"package.py": job % stays}), {}))
        look("True")
        with self.assertRaises(Refused): look("None")


if __name__ == "__main__": unittest.main()
