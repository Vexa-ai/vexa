"""The install as README.md writes it, on a fresh brain, and then every tool of the Starter package over /mcp.

Run: python3 packages/tests/fresh_brain_test.py
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN), git and brain/core/api/requirements.txt.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

from fresh_brain import REPO, FreshBrain, browser, tool

sys.path.insert(0, os.path.join(REPO, "brain", "installer"))
from pkg import wire                       # noqa: E402
from pkg.compiler import compile_package   # noqa: E402
from pkg.disk import from_disk             # noqa: E402

LEFT_OUT = shutil.ignore_patterns("__pycache__", ".venv", "results")


def commands():
    """the shell commands under «Install» in README.md"""
    with open(os.path.join(REPO, "brain", "packages", "README.md"), encoding="utf-8") as f:
        return re.search(r"## Install\n.*?```bash\n(.*?)```", f.read(), re.S).group(1)


def installed_copy(brain, git):
    """this tree in a folder of its own, as somebody downloads it: a git clone, or a released copy on a machine without git;
    then README.md's commands, run there -> the finished process"""
    top = brain.path("vexa")
    shutil.copytree(os.path.join(REPO, "brain"), os.path.join(top, "brain"), ignore=LEFT_OUT)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "VEXA_", "PKG_", "GIT_", "PYTHONPATH"))}
    env.update(HOME=brain.path("home"), PYTHONDONTWRITEBYTECODE="1", OPERATOR_ID=brain.operator, SIGNER_KEY=brain.path("keys", "signer.key"))
    programs = brain.path("bin")                         # python3 is this Python
    os.makedirs(env["HOME"])
    os.makedirs(programs)
    python = os.path.join(programs, "python3")           # not a link: through one, a virtual environment's Python loses its packages
    with open(python, "w", encoding="utf-8") as f:
        f.write('#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)
    os.chmod(python, 0o755)
    if git:
        env["PATH"] = programs + os.pathsep + env["PATH"]
        for words in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "t"]):
            brain.run("git", "-C", top, *words, env=env)
    else:
        env["PATH"] = programs
        brain.run(sys.executable, "-m", "pkg.release", "fresh", cwd=os.path.join(top, "brain", "installer"), env=env)
    return subprocess.run(["/bin/bash", "-c", commands().replace("https://brain.example.com", brain.origin)], cwd=top, env=env,
                          capture_output=True, text=True)


class Install(unittest.TestCase):
    def installs(self, git):
        brain = FreshBrain()
        self.addCleanup(brain.close)
        done = installed_copy(brain, git)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        lines = {line["package"]: line for line in map(json.loads, filter(lambda x: x.startswith("{"), done.stdout.splitlines()))
                 if "package" in line and "landed" in line}
        for name in ("base", "shell", "starter"):
            self.assertTrue(lines[name]["ok"] and lines[name]["landed"], lines[name])
        with open(brain.path("home", "operator.token"), encoding="utf-8") as f:
            operator = wire.Mcp(brain.origin, f.read().strip()).open()
        for name in lines:                               # each install is noted on its record, with or without a commit to name
            facts = operator.call("get_node", {"id": wire.key_id(brain.operator, "installed:" + name), "include": "facts",
                                               "fact_kinds": "package_installed"})["facts"]
            noted = facts[0]["body"] if isinstance(facts[0]["body"], dict) else json.loads(facts[0]["body"])
            self.assertEqual((noted["version"], bool(noted["commit"])), (lines[name]["version"], git))
        return brain

    def test_a_clone_and_every_tool(self):
        brain = self.installs(git=True)
        wire.HOME = brain.path("signed-in")              # an ordinary person signs in, as an agent does for them
        wire.signin(brain.origin, open_browser=browser)
        client = wire.Mcp(brain.origin).open()
        offered = lambda: {t["name"] for t in client.rpc("tools/list", {})["tools"]}
        used = set()

        def call(name, /, **given):
            used.add(name)
            return client.call(name, given)

        def made(name, /, **given):
            return call(name, **given)["results"][0]["id"]

        def body(record):
            held = client.call("get_node", {"id": record})["body"]
            return json.loads(held) if isinstance(held, str) else held

        def rev(record):
            return client.call("get_node", {"id": record})["rev"]

        def linked(src, dst):
            links = client.call("get_node", {"id": src, "include": "links"})["links"]
            return any(link["id"] == dst and link["dir"] == "out" for link in links)

        def opened(name, record, *then):
            """the tool opens the record, and only then are the record's own tools offered"""
            self.assertEqual(offered() & set(then), set())
            for other in then:
                with self.assertRaises(wire.Refused):
                    client.call(other, {})
            (needs,) = next(t for t in client.rpc("tools/list", {})["tools"] if t["name"] == name)["inputSchema"]["required"]
            self.assertEqual(call(name, **{needs: record})["now_open"], record)
            self.assertLessEqual(set(then), offered())

        acme = made("add_company", name="Acme", domain="acme.example", about="")
        bo = made("add_person", name="Bo", email="", title="Buyer", about="")
        pilot, other = (made("add_deal", name=n, company=acme, amount="", currency="", next_step="") for n in ("Pilot", "Second"))
        line = [{"speaker": "Bo", "at": "2026-01-05T10:00:00Z", "text": "Hello."}]
        weekly = made("save_meeting", platform="google_meet", native_id="abc", name="Weekly", status="active", started_at="", ended_at="", lines=line)
        self.assertTrue(linked(pilot, acme))

        opened("open_person", bo, "works_at_company")
        call("works_at_company", company=acme)
        self.assertTrue(linked(bo, acme))

        opened("open_deal", pilot, "set_deal_contact", "set_next_step")
        call("set_deal_contact", person=bo)
        call("set_next_step", next_step="Send the offer")
        call("win_pipeline", record=pilot, rev=rev(pilot))
        self.assertTrue(linked(pilot, bo))
        self.assertEqual([body(pilot)[k] for k in ("next_step", "stage")], ["Send the offer", "won"])
        call("lose_pipeline", record=other, rev=rev(other))
        self.assertEqual(body(other)["stage"], "lost")

        opened("open_meeting", weekly, "update_meeting", "met_in", "meeting_about")
        call("update_meeting", status="completed", ended_at="2026-01-05T10:30:00Z", lines=line * 2)
        call("met_in", person=bo)
        call("meeting_about", record=pilot)
        self.assertEqual((body(weekly)["status"], len(body(weekly)["lines"])), ("completed", 2))
        self.assertTrue(linked(bo, weekly) and linked(weekly, pilot))

        connection = made("connect_meetings", host="api.example.com")
        for name, given in (("list_my_meetings", {"limit": "1", "offset": "0"}), ("read_my_transcript", {"platform": "google_meet", "native_id": "abc"})):
            with self.assertRaisesRegex(wire.Refused, "404"):     # this brain runs no credential broker, so there is no such read
                call(name, connection=connection, **given)

        parts = compile_package(from_disk(os.path.join(REPO, "brain", "packages")), "starter")
        shipped = [json.loads(part) for path, part in parts.items() if path.startswith("tools/")]
        self.assertEqual({part["name"] for part in shipped if part.get("kind") == "Tool"}, used)

    def test_a_released_copy_without_git(self):
        self.installs(git=False)


if __name__ == "__main__":
    if not all(map(tool, ("initdb", "postgres", "psql"))):
        sys.exit("no PostgreSQL here: put its programs on the PATH, or name their folder in PG_BIN")
    unittest.main(warnings="ignore")
