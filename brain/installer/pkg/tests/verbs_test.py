"""The command: what each verb does, and its three exit codes. Runs against doubles/releases.py."""
import contextlib
import io
import json
import os
import shutil
import signal
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from doubles.releases import StandInBrain                               # noqa: E402
from pkg import __main__ as command, read, send                         # noqa: E402
from pkg.install import boundary, checks, in_force as kept, source                  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SMALL = os.path.join(HERE, "small")                                    # the small Base and Shell
STARTER = os.path.join(HERE, "..", "..", "..", "packages", "starter")  # the open package on them
OPEN = ("base", "shell", "starter")


class Verbs(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root, self.brain = os.path.join(holder.name, "packages"), StandInBrain()
        shutil.copytree(SMALL, self.root)
        shutil.copytree(STARTER, os.path.join(self.root, "starter"))
        for one in (mock.patch.object(boundary, "packages_only", lambda roots: None),
                    mock.patch.dict(os.environ, PKG_PACKAGES=self.root, VEXA_PKG_HOME=os.path.join(holder.name, "home"))):
            one.start()
            self.addCleanup(one.stop)

    def run_it(self, *args):
        """(exit code, what was printed); the seconds it took are kept beside it. Each run is a run of its own, as a process is."""
        source.checked.cache_clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(command.send, "HttpBrain", lambda *a, **k: self.brain):
            try:
                code = command.run(list(args))
            except SystemExit as end:
                code = end.code
        lines = out.getvalue().splitlines(True)
        self.seconds = [line for line in lines if line.startswith("seconds: ")]
        return code, "".join(line for line in lines if line not in self.seconds)

    def edit(self, package, before, after):
        path = os.path.join(self.root, package, "package.py")
        with open(path) as f:
            text = f.read()
        self.assertIn(before, text)
        with open(path, "w") as f:
            f.write(text.replace(before, after, 1))

    def in_force(self, package):
        return self.brain.read("installed:" + package)["version"]

    def test_try_writes_nothing(self):
        code, out = self.run_it("try", "install", *OPEN)
        self.assertEqual(code, 0)
        self.assertIn("+ Starter: type:Deal", out)
        self.assertIsNone(self.brain.read("type:Deal"))

    def test_an_install_says_what_the_schema_checks_found(self):
        with open(os.path.join(self.root, "schema-ceilings.json"), "w") as f:
            json.dump({}, f)
        code, out = self.run_it("install", *OPEN)
        self.assertEqual(code, 0)
        said = {line.split(":")[0]: line for line in out.splitlines() if line.startswith("schema ")}
        self.assertEqual(list(said), ["schema " + name for name in ("base", "shell", "starter")])
        self.assertRegex(said["schema starter"], r"text [1-9]\d* .* needs [1-9]")              # what is there is counted
        self.assertIn("above the ceiling: text ", said["schema starter"])

    def test_install_in_any_order_and_once_more(self):
        self.assertEqual(self.run_it("install", "starter", "shell", "base")[0], 0)
        self.assertEqual(self.run_it("install", *OPEN), (0, "nothing to change\n"))

    def test_an_edit_gets_the_next_version_and_sends_only_what_differs(self):
        self.run_it("install", *OPEN)
        first = self.in_force("shell")
        with open(os.path.join(self.root, "shell", "ui", "shell.css"), "a") as f:
            f.write("/* one more line */\n")
        code, out = self.run_it("install", "shell")
        self.assertEqual((code, self.in_force("shell")), (0, kept.next_patch(first)))
        self.assertIn("~ Shell: installed:shell", out)
        release = self.brain.read("release:Shell@" + self.in_force("shell"))
        self.assertEqual(release["base"], "release:Shell@" + first)
        self.assertIn("ui/shell.js", release["same"])
        whole = kept.files_of(self.brain, "Shell@" + self.in_force("shell"))
        self.assertTrue(whole["ui/shell.css"].endswith(b"/* one more line */\n"))
        self.assertEqual(self.run_it("install", "shell"), (0, "nothing to change\n"))

    def test_back_puts_the_release_before_in_force(self):
        self.run_it("install", *OPEN)
        before = self.brain.read("installed:shell")
        page = self.brain.read("shell:next:/panel/next/shell.css") or self.brain.read("shell:file:/panel/next/shell.css")
        with open(os.path.join(self.root, "shell", "ui", "shell.css"), "a") as f:
            f.write("/* one more line */\n")
        self.run_it("install", "shell")
        code, out = self.run_it("back", "shell@" + before["version"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.in_force("shell"), kept.next_patch(kept.next_patch(before["version"])))
        self.assertEqual(self.brain.read("shell:next:/panel/next/shell.css") or self.brain.read("shell:file:/panel/next/shell.css"), page)

    def test_a_package_ends_and_comes_again(self):
        self.run_it("install", *OPEN)
        self.assertEqual(self.run_it("end", "base")[0], 1)
        self.assertEqual(self.run_it("end", "starter")[0], 0)
        self.assertIn(self.brain.sid("type:Deal"), self.brain.ended)
        self.assertEqual(self.run_it("install", "starter")[0], 0)
        self.assertNotIn(self.brain.sid("type:Deal"), self.brain.ended)

    def test_an_ended_package_is_not_in_force(self):
        self.run_it("install", *OPEN)
        self.run_it("end", "starter", "shell")
        code, out = self.run_it("install", "starter")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^Starter uses Shell \S+, this brain has none\n$")
        for verb in ("end", "back"):
            code, out = self.run_it(verb, "shell")
            self.assertEqual(code, 1)
            self.assertIn("shell is not installed", out)

    def test_back_is_judged_as_an_install_is(self):
        self.run_it("install", *OPEN)
        before = self.in_force("starter")
        for judge in ("check_types", "check_uses"):
            with mock.patch.object(kept, judge, side_effect=read.Refused("not so")):
                self.assertEqual(self.run_it("back", "starter@" + before), (1, "not so\n"))
        for judge in ("refuse_over_limits", "refuse_crowding"):
            with mock.patch.object(checks, judge, side_effect=read.Refused("not so")):
                self.assertEqual(self.run_it("back", "starter@" + before), (1, "not so\n"))
        self.assertEqual(self.in_force("starter"), before)

    def test_a_type_that_was_dropped_and_comes_back_keeps_its_word(self):
        self.run_it("install", *OPEN)
        self.run_it("end", "starter")
        with mock.patch.object(kept, "check_update", side_effect=read.Refused("not so")):
            self.assertEqual(self.run_it("install", "starter"), (1, "not so\n"))
        self.assertIsNone(self.brain.read("type:Deal"))

    def test_a_type_of_an_ended_package_keeps_its_word_for_another(self):
        self.run_it("install", *OPEN)
        self.run_it("end", "starter")
        os.rename(os.path.join(self.root, "starter"), os.path.join(self.root, "sales"))
        self.edit("sales", 'Package("Starter"', 'Package("Sales"')
        with mock.patch.object(kept, "check_update", side_effect=read.Refused("not so")):
            self.assertEqual(self.run_it("install", "sales"), (1, "not so\n"))

    def test_back_takes_one_version_of_a_package(self):
        self.run_it("install", *OPEN)
        code, out = self.run_it("back", "base@1.0.0", "Base@1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("named twice", out)

    def test_an_edited_installer_only_looks(self):
        with mock.patch.object(boundary, "packages_only", side_effect=boundary.NotMain("pkg/send/http.py differs")):
            for args in (("install", "base"), ("end", "base"), ("back", "base@1.0.0")):
                code, out = self.run_it(*args)
                self.assertEqual(code, 1)
                self.assertIn("this installer was edited", out)
            self.assertEqual(self.run_it("try", "install", "base")[0], 0)
        self.assertIsNone(self.brain.read("installed:base"))

    def test_access_alone_is_written_too(self):
        self.run_it("install", *OPEN)
        self.brain.add("priya", {"kind": "Person", "name": "Priya"})
        priya, deal, unseen = self.brain.sid("priya"), self.brain.sid("type:Deal"), "00000009-0000-4000-8000-000000000000"
        gains = send.Answer("0", (), tuple({"who": who, "may": "see", "record": deal, "moves": "gains"} for who in (priya, unseen)), (), ())
        asked = []
        self.brain.apply = lambda request: asked.append(request) or gains
        code, out = self.run_it("install", "base")
        self.assertEqual((code, asked[-1].get("only"), len(asked)), (0, sorted(command.KINDS), 1))
        self.assertIn('"Priya" (Person %s) gains the right to see "Deal" (Type %s)' % (priya, deal), out)
        self.assertIn("a record that this sign-in may not see (%s) gains the right" % unseen, out)

    def test_who_cannot_be_named_after_a_write_does_not_undo_what_is_said_of_it(self):
        self.run_it("install", *OPEN)
        gains = send.Answer("0", (), ({"who": self.brain.sid("priya"), "may": "see", "record": self.brain.sid("type:Deal"), "moves": "gains"},), (), ())
        self.brain.apply = lambda request: gains
        for stop in (send.NoAnswer("away"), SystemExit("the sign-in has ended"), KeyError("nodes")):
            with mock.patch.object(self.brain, "called", side_effect=stop):
                code, out = self.run_it("install", "base", "--only", "new")
                self.assertEqual(code, 0, out)
                self.assertIn("written; who and what", out)
                self.assertNotEqual(self.run_it("try", "install", "base")[0], 0)       # at a look nothing is written yet

    def test_what_stops_the_command_is_said_on_one_line(self):
        with mock.patch.object(command.send, "look", side_effect=SystemExit("no\nand \u202eno")):
            self.assertEqual(self.run_it("try", "install", *OPEN), (1, "no\\u000aand \\u202eno\n"))

    def test_an_answer_that_never_came_is_said_as_not_known(self):
        class Deaf(StandInBrain):
            def apply(self, request):
                if "dry_run" in request:
                    return super().apply(request)
                raise send.NoAnswer("nobody there")
        self.brain = Deaf()
        code, out = self.run_it("install", "base")
        self.assertEqual(code, 1)
        self.assertIn("it is not known whether this was written", out)
        self.assertEqual(self.logged()[-1]["ended"], "no answer")

    def test_a_stop_during_the_write_is_logged_once_and_said_as_not_known(self):
        before = signal.signal(signal.SIGTERM, command.on_term)
        self.addCleanup(signal.signal, signal.SIGTERM, before)

        def ctrl_c():
            raise KeyboardInterrupt

        def term():
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)

        for stop, status in ((ctrl_c, 130), (term, 143)):
            class Stopped(StandInBrain):
                def apply(self, request):
                    if "dry_run" in request:
                        return super().apply(request)
                    stop()
            self.brain, lines = Stopped(), len(self.logged())
            code, out = self.run_it("install", "base")
            self.assertEqual(code, status, out)
            self.assertIn("stopped: it is not known whether this was written", out)
            self.assertEqual([line["ended"] for line in self.logged()[lines:]], ["interrupted"], stop.__name__)

    def test_a_stop_after_the_write_or_before_it_says_which(self):
        self.run_it("install", *OPEN)
        gains = send.Answer("0", (), ({"who": self.brain.sid("ann"), "may": "see", "record": self.brain.sid("type:Deal"), "moves": "gains"},), (), ())
        self.brain.apply = lambda request: gains
        lines = len(self.logged())
        with mock.patch.object(command.send, "say", side_effect=KeyboardInterrupt):
            code, out = self.run_it("install", "base", "--only", "new")
        self.assertEqual((code, out.endswith("stopped: it was written\n")), (130, True), out)
        self.assertEqual([line["ended"] for line in self.logged()[lines:]], ["written"])
        with mock.patch.object(command.send, "look", side_effect=KeyboardInterrupt):
            code, out = self.run_it("install", "base", "--digest", "0")
        self.assertEqual((code, out.endswith("stopped: nothing was written\n")), (130, True), out)
        self.assertEqual([line["ended"] for line in self.logged()[lines:]], ["written", "interrupted"])

    def logged(self):
        path = os.path.join(send.home(), "installs.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f]

    def test_a_refusal_ends_with_1_and_one_sentence(self):
        code, out = self.run_it("install", "starter")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^Starter uses \w+ \S+, this brain has none\n$")

    def test_what_a_release_takes_away_is_said(self):
        path = os.path.join(self.root, "starter", "models", "crm.py")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("    domain = Field(", "    fax = Field(max=40)\n    domain = Field(", 1))
        self.run_it("install", *OPEN)
        with open(path, "w") as f:
            f.write(text)
        self.assertIn("starter takes away fax of Company\n", self.run_it("try", "install", "starter")[1])

    def test_what_is_not_understood_ends_with_2(self):
        for args in (["mend"], ["install"], ["try", "starter"], ["install", "base", "--only", "all"],
                     ["install", "base", "--only", "new,misfits"], ["install", "base", "--only", "new", "--digest", "0"],
                     ["install", "base", "--only", "new", "--accept-misfits", "Deal"], ["try", "install", "base", "--digest", "0"]):
            self.assertEqual(self.run_it(*args)[0], 2, args)

    def test_an_install_is_one_request_and_looks_only_when_there_is_something_to_say(self):
        asked, real = [], self.brain.apply
        self.brain.apply = lambda request: asked.append(request) or real(request)
        self.assertEqual(self.run_it("install", *OPEN)[0], 0)
        self.assertEqual([sorted(set(one) - {"releases"}) for one in asked], [["only", "request_id"]])
        asked.clear()
        misfits = send.Answer("0", (), (), ({"kind": "Deal", "records": 100, "misfits": 1, "why": "too long"},), (),
                              ({"package": "Starter", "record": "x", "stage": "substrate", "why": ["too long"]},))
        way = send.Answer("0", (), (), (), ({"package": "Base", "what": "taken", "name": "x", "why": "x is taken"},))
        for reason, answer, code, ways in (("not_only_these", misfits, 0, ["only", "dry_run", "digest"]), ("in_the_way", way, 1, ["only", "dry_run"])):
            def apply(request, reason=reason, answer=answer):
                asked.append(next(name for name in ("only", "dry_run", "digest") if name in request))
                if "only" in request:
                    raise send.Refused(reason, "no")
                return answer
            asked.clear()
            self.brain.apply = apply
            ended, out = self.run_it("install", "base")
            self.assertEqual((ended, asked), (code, ways), out)
            self.assertIn("1 of 100 records do not fit" if code == 0 else "in the way of Base: x is taken", out)

    def test_misfits_that_nobody_may_change_are_asked_about_where_the_brain_stops_at_them(self):
        asked, real = [], self.brain.apply
        self.brain.left = {"Company": (9, 1)}

        def run(*args):
            """(exit code, what the brain was asked, how it was logged, what was printed)"""
            asked.clear()
            with mock.patch.object(self.brain, "apply", lambda request: asked.append(next(w for w in ("only", "dry_run", "digest") if w in request)) or real(request)):
                code, out = self.run_it(*args)
            return (code, list(asked), self.logged()[-1]["ended"]), out
        for verb, ways in ((["install"], ["only", "dry_run"]), (["try", "install"], ["dry_run"])):
            ended, out = run(*verb, *OPEN)
            self.assertEqual(ended, (1, ways, "in the way"), out)
            self.assertIn("Company: 1 of 9 records do not fit", out)
            self.assertIn("too many records would not fit; to go on: --accept-misfits Company", out)
            self.assertEqual(self.brain.in_force, {})
        ended, out = run("install", *OPEN, "--accept-misfits", "Company")
        self.assertEqual(ended, (0, ["dry_run", "digest"], "written"), out)
        for args, ways in ((["install", *OPEN], ["only"]), (["try", "install", *OPEN], ["dry_run"]), (["install", *OPEN, "--accept-misfits", "Company"], ["dry_run"])):
            ended, out = run(*args)
            self.assertEqual(ended, (0, ways, "looked"), out)                          # nothing would change: nothing is asked or written

    def test_one_misfit_in_ten_goes_in_with_the_one_request(self):
        self.brain.left = {"Company": (10, 1)}
        code, out = self.run_it("install", *OPEN)
        self.assertEqual((code, self.logged()[-1]["ended"]), (0, "written"), out)
        self.assertIn("Company: 1 of 10 records do not fit", out)
        self.assertNotIn("--accept-misfits", out)

    def test_the_seconds_of_each_part_are_said_and_logged(self):
        self.run_it("install", *OPEN)
        self.assertRegex("".join(self.seconds), r"^seconds: compile \d+\.\d, read \d+\.\d, write \d+\.\d, all \d+\.\d; \d+ requests, \d+ KB, \d+ rounds, slowest \w+ \d+\.\d\n$")
        self.assertEqual(list(self.logged()[-1]["took"]), ["compile", "read", "write"])

    def test_an_edited_installer_writes_nothing(self):
        """It is asked beside the reading, however long it takes, and said before what else is wrong; a look is let through"""
        asked = []

        def slowly(roots):
            time.sleep(0.5)
            asked.append(roots)
            raise boundary.NotMain("one file differs")
        with mock.patch.object(boundary, "packages_only", slowly), mock.patch.object(self.brain, "apply", side_effect=AssertionError("sent")):
            for args in (["install", *OPEN], ["install", "nothing-here"], ["back", "starter@1.0.0"], ["end", "starter"]):
                code, out = self.run_it(*args)
                self.assertEqual((code, "this installer was edited, so it can only look (try): one file differs" in out), (1, True), out)
        self.assertEqual(len(asked), 4)
        with mock.patch.object(boundary, "packages_only", slowly):
            self.assertEqual(self.run_it("try", "install", *OPEN)[0], 0)

    def test_a_stopped_request_says_its_seconds_too(self):
        late = command.send.Refused("bound", "the transaction ran past its time bound")
        for args, part in ((["install", *OPEN], "write"), (["try", "install", *OPEN], "look")):
            with mock.patch.object(self.brain, "apply", side_effect=late):
                code, out = self.run_it(*args)
            self.assertEqual((code != 0, self.logged()[-1]["ended"]), (True, "bound"), out)
            self.assertRegex("".join(self.seconds), r"^seconds: compile \d+\.\d, read \d+\.\d, %s \d+\.\d, all \d+\.\d; \d+ requests, \d+ KB, \d+ rounds, slowest \w+ \d+\.\d\n$" % part)

    def test_each_request_is_one_line_in_the_log(self):
        self.run_it("install", *OPEN)
        self.run_it("install", *OPEN)
        self.assertEqual([line["ended"] for line in self.logged()], ["written", "looked"])


if __name__ == "__main__":
    unittest.main()
