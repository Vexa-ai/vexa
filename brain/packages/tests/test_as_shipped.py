"""What anyone who installs People, Meetings, Calls, Wiki or Jobs relies on, read from their sources. No brain needed.

Run: python3 brain/packages/tests/test_as_shipped.py
"""
import ast
import os
import re
import sys
import unittest

PACKAGES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIVE = ("people", "meetings", "calls", "wiki", "jobs")
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)


def files(folder, *endings):
    """(path in the package, text) of what is installed: not its README and not its tests"""
    root = os.path.join(PACKAGES, folder)
    for at, _, names in os.walk(root):
        for name in sorted(names):
            path = os.path.relpath(os.path.join(at, name), root)
            if name.endswith(endings) and name != "README.md" and path.split(os.sep)[0] != "tests":
                with open(os.path.join(at, name), encoding="utf-8") as f:
                    yield path, f.read()


def classes(folder, path=None):
    """{class name: {field: its expression}} of a package, or of one file of it"""
    return {one.name: {part.targets[0].id: part.value for part in one.body if isinstance(part, ast.Assign) and isinstance(part.targets[0], ast.Name)}
            for at, text in files(folder, ".py") if path in (None, at)
            for one in ast.parse(text).body if isinstance(one, ast.ClassDef)}


def constant(folder, path, name):
    tree = ast.parse(dict(files(folder, ".py"))[path])
    return next(ast.literal_eval(one.value) for one in tree.body if isinstance(one, ast.Assign) and one.targets[0].id == name)


class NobodyInParticular(unittest.TestCase):
    def test_no_package_holds_the_id_of_a_record(self):
        for folder in FIVE:
            for path, text in files(folder, ".py", ".md", ".json"):
                self.assertEqual(UUID.findall(text), [], folder + "/" + path)

    def test_nobody_but_a_packages_own_automations_is_let_in(self):
        for folder in FIVE:
            for name, fields in classes(folder).items():
                self.assertNotIn("readers", fields, name)
                if "members" in fields:
                    self.assertEqual(ast.literal_eval(fields["members"]), ["@automation"], name)


class DomainIndex(unittest.TestCase):
    MADE = classes("people", os.path.join("automations", "domains.py"))

    def test_only_shared_companies_are_indexed(self):
        for name, fields in self.MADE.items():
            self.assertEqual(ast.unparse(fields["scope"]), "Companies" if name.startswith("CompanyDomain") else "CompanyDomains", name)
        shared = classes("people", os.path.join("setup", "domains.py"))["Companies"]
        self.assertEqual(ast.literal_eval(shared["key"]), "collection:companies")

    def test_what_is_published_is_a_domain_and_an_id(self):
        for name, fields in self.MADE.items():
            if name.startswith("DomainCompany"):
                step = {word.arg: word.value for word in fields["steps"].elts[0].keywords}
                self.assertEqual(ast.unparse(step["in_"]), "DomainIndex")
                self.assertEqual({key.value for key in step["body"].keys}, {"kind", "domain", "company"})
                self.assertIn("record.domain not in FREE_MAIL", ast.unparse(fields["when"]))

    def test_agents_read_every_free_mailbox_the_index_leaves_out(self):
        seeded = classes("people", os.path.join("setup", "domains.py"))["EmailDomainsRecord"]["body"]
        whole = ast.literal_eval(seeded)["free_mail"]
        self.assertEqual(len(whole), len(set(whole)))
        self.assertLess(set(constant("people", os.path.join("setup", "keys.py"), "FREE_MAIL")), set(whole))


class Service(unittest.TestCase):
    def test_the_meeting_services_host_is_one_line(self):
        hosts = [(name, ast.literal_eval(fields["host"])) for name, fields in classes("meetings").items() if "host" in fields]
        self.assertEqual(hosts, [("VexaMeetings", "api.cloud.vexa.ai")])

    def test_a_grant_lasts_the_same_however_it_is_given(self):
        made = classes("meetings")
        self.assertEqual(ast.literal_eval(made["FirstGrant"]["value"])["days"], ast.literal_eval(made["VexaMeetings"]["grant_days"]))

    def test_whichever_event_runs_first_makes_the_call(self):
        hooks = classes("meetings", os.path.join("automations", "hooks.py"))
        for name in ("CallFromHook", "StartedFromHook", "EndedFromHook"):
            self.assertEqual(ast.unparse(hooks[name]["steps"].elts[0]), "do.use(FileCall)", name)
            for needed in ("meeting.id", "meeting.user_id", "meeting.status", "body.created_at"):
                self.assertIn(needed + ")", ast.unparse(hooks[name]["when"]), name)

    def test_a_missed_call_is_filed_only_when_it_began_after_the_person_connected(self):
        # the step's own list, read as the installer reads it and worked out as the core works it out
        sys.path[:0] = [os.path.dirname(PACKAGES), os.path.join(os.path.dirname(PACKAGES), "installer")]
        from core.api.language import values
        from pkg.words.automation import Reader
        step = classes("meetings", os.path.join("automations", "sweep.py"))["SweepBots"]["steps"].elts[1]
        each = Reader(lambda name: None, "SweepBots").value(next(word.value for word in step.keywords if word.arg == "each"))
        calls = [{"id": 1, "status": "completed", "created_at": "2030-01-07T09:59:59Z"},          # before the connect
                 {"id": 2, "status": "completed", "created_at": "2030-01-07T12:00:01+02:00"},     # one second after, in another zone
                 {"id": 3, "status": "failed", "created_at": "2030-01-07T11:00:00.123456Z"},
                 {"id": 4, "status": "active", "created_at": "2030-01-07T11:00:00Z"},             # CallFromSweep's
                 {"id": 5, "status": "completed"}, {"id": 6, "status": "deleted", "created_at": "2030-01-07T11:00:00Z"}]

        def filed(record):
            there, made = values.value(each["list"], {"answer": {"meetings": calls}, "record": record})
            self.assertTrue(there)
            return [call["id"] for call in made]
        self.assertEqual(filed({"connected_at": "2030-01-07T10:00:00Z"}), [2, 3])
        self.assertEqual(filed({"connected_at": "2030-01-07T12:00:00Z"}), [])      # a first connect files nothing old
        self.assertEqual(filed({}), [])                                            # nor does an account with no time kept


class SharedWiki(unittest.TestCase):
    TOOLS = classes("wiki", os.path.join("tools", "write_article.py"))

    def test_every_edit_in_the_history_names_its_revision(self):
        for name, fields in self.TOOLS.items():
            for step in fields["steps"].elts:
                if "'kind': 'edited'" in ast.unparse(step) and name != "WriteArticle":     # a new article has none before it
                    self.assertIn("'rev': arg.rev", ast.unparse(step), name)

    def test_every_tool_that_writes_words_warns_of_private_ones(self):
        said = {one.name: ast.get_docstring(one) for _, text in files("wiki", "write_article.py")
                for one in ast.parse(text).body if isinstance(one, ast.ClassDef)}
        for name in ("WriteArticle", "AddSection", "EditSection", "ReplaceInSection", "EditLead", "SetHatnote", "AskWiki", "TalkAbout"):
            self.assertIn("never words from a record only you can read", " ".join(said[name].split()), name)

    def test_a_citation_and_a_question_hold_nothing_of_their_source(self):
        # whoever reads the article reads its facts; the source has readers of its own
        cite, ask = (ast.unparse(self.TOOLS[name]["steps"].elts[0]) for name in ("Cite", "AskWiki"))
        self.assertEqual(set(re.findall(r"arg\.(\w+)", cite)), {"article", "n", "kind_", "source", "said_at"})
        self.assertEqual(set(re.findall(r"arg\.(\w+)", ask)), {"question"})

    def test_a_closed_wiki_says_who_opens_it(self):
        for name, fields in self.TOOLS.items():
            if "@seed:collection:" in ast.unparse(fields["steps"]):
                said = next(ast.get_docstring(one) for _, text in files("wiki", "write_article.py")
                            for one in ast.parse(text).body if getattr(one, "name", "") == name)
                self.assertIn("until the operator allows it", " ".join(said.split()), name)


class SecondPerson(unittest.TestCase):
    """What a person who did not install the packages can do on their first day."""

    def test_no_tool_files_into_a_packages_own_collection(self):
        # only the operator may file there; Wiki's shared collection is the exception, opened by the operator's own grant
        for folder in ("people", "meetings", "calls", "jobs"):
            for path, text in files(folder, ".py"):
                if path.split(os.sep)[0] == "tools":
                    self.assertNotIn("@seed:collection:", text, folder + "/" + path)

    def test_everyone_reads_the_practices_and_roles(self):
        seen = 0
        for folder in FIVE:
            for name, fields in classes(folder).items():
                if "body" in fields and ast.unparse(fields["kind"]) in ("JobPractice", "Role", "McpAction", "CompanyResearch"):
                    self.assertTrue("public" in fields and ast.literal_eval(fields["public"]), name)
                    seen += 1
        self.assertGreater(seen, 15)

    def test_a_rule_is_written_without_touching_the_shared_practice(self):
        tools = classes("jobs", os.path.join("tools", "inbox.py"))
        for name in ("SteerJob", "TeachJob", "ProposeRule", "KeepRule", "TurnOffRule", "EditRule"):
            self.assertNotIn("on=arg.practice", ast.unparse(tools[name]["steps"]), name)
        self.assertIn("on=arg.practice", ast.unparse(tools["SetBase"]["steps"]))

    def test_a_persons_goal_is_never_written_on_the_call(self):
        for name, fields in classes("calls").items():
            for step in getattr(fields.get("steps"), "elts", []):
                body = ast.unparse(step)
                if "on=arg.meeting" in body or "'kind': 'Meeting'" in body:
                    self.assertNotIn("'goal'", body, name)

    def test_a_topic_is_its_makers_own(self):
        self.assertNotIn("Filed", ast.unparse(classes("calls", os.path.join("tools", "edit_brief.py"))["AddTopic"]["steps"]))

    def test_an_agent_is_told_whose_jobs_and_rules_to_follow(self):
        said = {one.name: " ".join((ast.get_docstring(one) or "").split()) for _, text in files("jobs", ".py")
                for one in ast.parse(text).body if isinstance(one, ast.ClassDef)}
        for name in ("Inbox", "JobRules"):
            self.assertIn("by is you", said[name])
            self.assertLessEqual(len(said[name]), 300, name)      # an agent is given no more of it
        self.assertIn("a job someone else wrote", dict(files("jobs", ".md"))[os.path.join("practices", "work-the-queue.md")])

    def test_calls_runs_nothing_by_itself(self):
        self.assertFalse([path for path, _ in files("calls", ".py") if path.split(os.sep)[0] == "automations"])


class Practices(unittest.TestCase):
    def test_every_practice_named_is_there(self):
        for folder in FIVE:
            named = {name for _, text in files(folder, ".py") for name in re.findall(r'text_file\("(practices/[^"]+)"\)', text)}
            self.assertEqual(named - {path for path, _ in files(folder, ".md")}, set(), folder)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
