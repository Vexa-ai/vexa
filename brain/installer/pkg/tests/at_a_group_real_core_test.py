"""`--at <group>` on a real core (packages/tests/fresh_brain.py): try, install, back and end at a group that a person made, beside the same
packages in force for everyone.

    python3 installer/pkg/tests/at_a_group_real_core_test.py
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import contextlib
import io
import os
import shutil
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), os.path.join(HERE, "..", "..", "..", "packages", "tests")]
from fresh_brain import BRAIN, FreshBrain, browser, tool                 # noqa: E402
from pkg import __main__ as command                                      # noqa: E402
from pkg.install import boundary                                         # noqa: E402
from pkg.schema.records import Records                                   # noqa: E402
from pkg.send import HttpBrain                                           # noqa: E402
from pkg.send.sign_in import register                                    # noqa: E402


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class AtAGroup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.root = cls.server.path("packages")
        shutil.copytree(os.path.join(HERE, "small"), cls.root)
        shutil.copytree(os.path.join(BRAIN, "packages", "starter"), os.path.join(cls.root, "starter"))
        for one in (mock.patch.object(boundary, "packages_only", lambda roots: None), mock.patch.dict(os.environ, PKG_PACKAGES=cls.root)):
            one.start()
            cls.addClassCleanup(one.stop)
        cls.signed("operator", cls.server.operator)
        for name in ("priya", "tom"):
            with cls.home(name):
                register(cls.server.origin, lambda url, name=name: browser(url, name + "@example.com"), 60)
                cls.signed(name, Records(HttpBrain(cls.server.origin)).answer("whoami", {})["caller"])
        cls.team = cls.group("tom", "Team")
        cls.inner = cls.group("tom", "Inner", cls.team)

    @classmethod
    def home(cls, name):
        return mock.patch.dict(os.environ, VEXA_PKG_HOME=cls.server.path(name))

    @classmethod
    def signed(cls, name, person):
        """a signed token that names the person, in a file"""
        with os.fdopen(os.open(cls.server.path(name + ".token"), os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write(cls.server.run(sys.executable, "-m", "core.api.request.caller_tokens", "issue", cls.server.path("keys", "signer.key"), person,
                                   env=dict(os.environ, PYTHONPATH=BRAIN)))

    @classmethod
    def group(cls, name, called, above=None):
        with cls.home(name):
            records = Records(HttpBrain(cls.server.origin))
            me = records.answer("whoami", {})["caller"]
            made = records.write([{"op": "node", "body": {"kind": "Group", "name": called}}])[0]["id"]
            records.write([{"op": "link", "src": me, "dst": made, "kind": "member"}]
                          + ([{"op": "link", "src": made, "dst": above, "kind": "member"}] if above else []))
            return made

    def pkg(self, name, *args):
        """(exit code, what was printed) of the command, as this person, or as the operator"""
        out = io.StringIO()
        with self.home(name), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = command.run([*args, "--brain", self.server.origin, "--token-file", self.server.path(name + ".token")])
            except SystemExit as end:
                code = end.code
        return code, out.getvalue()

    def does(self, name, *args):
        code, out = self.pkg(name, *args)
        self.assertEqual(code, 0, out)
        return out

    def refused(self, name, *args):
        code, out = self.pkg(name, *args)
        self.assertEqual(code, 1, out)
        return out

    def in_force(self, package, at=None, here=False):
        return (HttpBrain(self.server.origin, self.server.path("tom.token"), at=at).read("installed:" + package, here=here) or {}).get("version")

    def edit(self, package):
        with open(os.path.join(self.root, package, "package.py"), "a") as f:
            f.write("\n# one more line\n")

    def test_a_group_has_its_own_and_the_nearest_above_counts(self):
        at = ("--at", self.team)
        self.does("operator", "install", "base", "shell")
        everywhere = self.in_force("base")
        looked = self.does("tom", "try", "install", "starter", *at)
        self.assertIn("+ Starter: type:Deal", looked)
        self.assertIsNone(self.in_force("starter", self.team))
        self.does("tom", "install", "starter", *at)
        first = self.in_force("starter", self.team)
        self.assertEqual((self.in_force("starter"), self.in_force("starter", self.team, here=True)), (None, first))
        self.assertEqual(self.in_force("starter", self.inner), first)                 # it holds in the group inside
        self.assertIsNone(self.in_force("starter", self.inner, here=True))
        self.assertIn("nothing to change", self.does("tom", "install", "starter", *at))

        self.edit("starter")                                                          # the next version is the group's own
        self.does("tom", "install", "starter", *at)
        second = self.in_force("starter", self.team)
        self.assertNotEqual(second, first)
        self.does("tom", "back", "starter@" + first, *at)
        self.assertNotIn(self.in_force("starter", self.team), (first, second))

        self.assertIn("declared at the top only", self.refused("tom", "install", "shell", *at))
        self.assertEqual(self.in_force("base"), everywhere)

        self.assertIn("no group " + self.team, self.refused("priya", "try", "install", "starter", *at))
        self.assertIn("no group " + self.team, self.refused("operator", "try", "install", "starter", *at))

        self.does("tom", "end", "starter", *at)
        self.assertIsNone(self.in_force("starter", self.team))

        self.does("operator", "install", "starter")                                   # for everyone, and at the group its own beside it
        self.does("tom", "install", "starter", *at)
        everyones, own = self.in_force("starter"), self.in_force("starter", self.team)
        self.assertEqual(self.in_force("starter", self.inner), own)
        self.assertNotEqual(everyones, own)
        self.does("operator", "end", "starter")
        self.assertRegex(self.does("operator", "try", "end", "shell", "base"), r"Base ends for everyone; \d+ packages in groups still use it")
        self.assertEqual((self.in_force("starter"), self.in_force("starter", self.team)), (None, own))
        self.does("operator", "install", "starter")
        self.does("tom", "end", "starter", *at)
        self.assertEqual(self.in_force("starter", self.team), self.in_force("starter"))   # what holds from above is back


if __name__ == "__main__":
    unittest.main()
