"""Somebody new comes to a Brain with Packages in it, lets their assistant in, and writes with a Tool of each Package from the first minute. What they write is
theirs, and nobody else reads it. BRAIN_PACKAGES names the folder where the Packages lie; without it there is nothing to try."""

import base64
import hashlib
import os
import re
import unittest
import urllib.parse

from core.tests import brain
from installer.install import installs
from installer.send.brain import send
from installer.send.bundle import bundle

PACKAGES = [os.path.join(os.environ.get("BRAIN_PACKAGES", ""), name) for name in ("shell", "research", "crm", "wiki", "pages", "meetings", "calendar")]
ICON = "M3 3h14v14H3z"
PAGE = "<vexa-theme></vexa-theme><style>html,body{background:var(--bg);color:var(--text-1)}</style><h1>Hello</h1>"
BACK, VERIFIER = "http://127.0.0.1:5000/back", "v" * 43
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


class ByPerson:
    """The Brain as the installer speaks to it, with the cookie of a Keeper in place of a key."""
    def __init__(self, keeper): self.keeper = keeper
    def ask(self, method, path, body=None, key=None, seconds=30): return self.keeper.ask(method, path, body)

    def puts_in(self, folders):
        """As whoever installs does: first a look, then just what was seen."""
        packages = installs(folders, self, None)
        send(bundle(packages, seen=send(bundle(packages), self, None).seen), self, None)


class Assistant:
    """A program that a person let in, with all they have and all their Connections, to change what it gets."""
    def __init__(self, person):
        self.brain = person.brain
        client = person.brain.ask("POST", "/api/oauth/register", {"client_name": "Assistant", "redirect_uris": [BACK]}, dict(brain.EDGE)).body["client_id"]
        asked = {"client_id": client, "redirect_uri": BACK, "response_type": "code", "code_challenge": CHALLENGE, "code_challenge_method": "S256", "state": "7"}
        page = person.ask("GET", "/api/oauth/authorize?" + urllib.parse.urlencode(asked)).body.decode()
        fields = re.findall(r"<input type=(\w+)[^>]* name=(\w+) value='([^']*)'( checked)?", page)
        chosen = {("all", "yes"), ("right", "change"), *((name, value) for type, name, value, checked in fields if type == "hidden" or checked or name == "connection")}
        pressed = [("answer", "yes"), *chosen]                      # as a browser sends the form
        sent = person.ask("POST", "/api/oauth/consent", form(pressed), content_type="application/x-www-form-urlencoded")
        code = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(sent.headers["location"]).query))["code"]
        got = person.brain.ask("POST", "/api/oauth/token", form({"grant_type": "authorization_code", "client_id": client, "code": code, "code_verifier": VERIFIER}),
                               {**brain.EDGE, "content-type": "application/x-www-form-urlencoded"})
        self.key = got.body["access_token"]

        self.session = self.asks("initialize").headers["mcp-session-id"]

    def asks(self, method, **params):
        by = {"mcp-session-id": self.session} if hasattr(self, "session") else {}
        return self.brain.ask("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, {**brain.EDGE, "authorization": "Bearer " + self.key, **by})

    def calls(self, tool, **inputs): return self.asks("tools/call", name=tool, arguments=inputs).body["result"]["structuredContent"]


def first_id(said):
    """of what one Step wrote: a Tool that goes over a list answers with a list"""
    while isinstance(said, list) and said: said = said[0]
    return said.get("id") if said else None


def job_of(person, results):
    """Of what was written, the job: what was asked for with it is made before it."""
    return next(id for id in map(first_id, results) if id and person.reads(id).body["body"]["kind"] == "AgentJob")


def form(fields): return urllib.parse.urlencode(fields).encode()


@unittest.skipUnless(os.path.isdir(PACKAGES[0]), "BRAIN_PACKAGES names no folder with the Packages")
class ANewPerson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here = cls.enterClassContext(brain.whole("a_new_person"))
        ByPerson(here.sign_in("Dana")).puts_in(PACKAGES)
        cls.nora, cls.boris = here.sign_in("Nora"), here.sign_in("Boris")

    def test_through_an_assistant(self):
        nora, theirs = Assistant(self.nora), []

        def makes(tool, **inputs):
            said = nora.calls(tool, **inputs)
            self.assertIn("results", said, tool)
            theirs.append(said["results"][0]["id"])
            return theirs[-1]

        company = makes("add_company", name="Larkfield", domain="larkfield.example", picture="none", not_these=[])
        category = makes("make_category", name="Birds", about="All that flies", icon=ICON)
        makes("new_page", name="Hello", html=PAGE, asks={})
        makes("next_step", about=company, title="Send the offer", due="")
        said = nora.calls("set_icon", of=category, rev=1, icon=ICON + "M5 5h1")
        self.assertIn("results", said)
        self.assertEqual([self.nora.reads(id).status for id in theirs], [200] * len(theirs))
        self.assertEqual([self.boris.reads(id).status for id in theirs], [404] * len(theirs))

    def test_everybody_may_connect_a_service_of_their_own(self):
        for person in (self.nora, self.boris):
            offered = person.ask("GET", "/api/connections").body
            self.assertEqual({one["name"] for one in offered}, {"google-calendar", "vexa-meetings"})
            self.assertEqual([person.ask("GET", "/connect/" + one["id"]).status for one in offered], [200, 200])

    def test_in_the_browser(self):
        """by the buttons of the panel; and the page that was asked for is written by an assistant that was given the link of its job"""
        def presses(tool, **inputs):
            said = self.nora.ask("POST", "/v1/tool", {"name": tool, "inputs": inputs})
            self.assertEqual(said.status, 200, (tool, said.body))
            return said.body["results"]

        company = presses("add_company", name="Oakfield", domain="oakfield.example", picture="none", not_these=[])[0]["id"]
        presses("make_category", name="Trees", about="All that stands", icon=ICON)
        asked = presses("ask_for_page", text="A page that says hello")
        page, job = asked[0]["id"], job_of(self.nora, asked)
        research = job_of(self.nora, presses("research", about=company))
        presses("give_to_my_agent", job=research, rev=1)

        agent = Assistant(self.nora)
        def does(node, tool, **inputs):
            said = agent.calls(tool, open_rev=self.nora.reads(node).body["rev"], **inputs)
            self.assertNotIn("reason", said, (tool, said))

        agent.calls("open", node=job)
        does(job, "took_job", taken_by="Assistant")
        does(job, "reached", said="Writing the page")
        agent.calls("open", node=page)
        does(page, "edit_page", html=PAGE, name="Hello again")
        said = agent.calls("did_step", job=job, text="Wrote the page", wrote=page)
        self.assertNotIn("reason", said, said)
        agent.calls("open", node=job)
        does(job, "finish_job", said="The page stands")
        self.assertEqual(self.nora.reads(page).body["body"]["name"], "Hello again")
        self.assertEqual(self.nora.reads(job).body["body"]["stage"], "done")
        self.assertEqual(self.boris.reads(page).status, 404)


if __name__ == "__main__": unittest.main()
