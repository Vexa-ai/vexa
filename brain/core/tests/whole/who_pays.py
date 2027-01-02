"""An agent beside the Brain does what somebody without a key asked for: once they said yes to it, by the key of the Brain, and with no words going out but those that stood
on the page. The Brain, the key of the agent and the Packages are real; the agent, the Broker and the model behind it are stand-ins. BRAIN_PACKAGES names the folder with the Packages."""

import http.server
import os
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

from a_new_person import PACKAGES, Assistant, ByPerson, first_id, job_of

from core.api.nodes.settings import set_setting
from core.api.request.forms import Caller
from core.tests import brain
from shared.stand.agent import StandInAgent
from shared.stand.model import answer
from shared.stand.service import StandInBroker

THE_KEY, WORDS = "44444444-4444-4444-8444-444444444444", "Oakfield oakfield.example"
A_MODEL = {"id": "made-up", "name": "Made up", "says": "For every work", "window": 200000, "answer": 4096, "effort": "low", "prices": [{"in": 100, "out": 500}], "search": 1}
FOUND = [{"text": "Oakfield plants trees.", "sources": ["https://oakfield.example/about"]}]


class Model:
    """In a job that may search it does so once. It writes nothing, and says what it found."""
    searched = False

    def ask_model(self, messages, tools):
        if tools == ["public_web_search"]:
            self.searched = True
            return {**answer({"says": ""}), "content": FOUND}
        if "public_web_search" in tools and not self.searched:
            said = answer({"calls": "", "inputs": {}})
            said["content"][0] |= {"name": "public_web_search", "input": {}}
            return said
        return answer({"says": "It plants trees."})


def served(broker):
    """The Broker at an address of its own on this computer."""
    class Door(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            asked = urllib.request.Request("http://broker.example" + self.path, self.rfile.read(int(self.headers["content-length"])))
            try: said = broker.open(asked, 10)
            except urllib.error.HTTPError as no: said = no
            self.send_response(said.status)
            self.end_headers()
            self.wfile.write(said.read())

        def log_message(self, *said): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def an_agent_beside(test, here):
    """One that takes the jobs of everybody, until the test is over. Its key is made as whoever runs the Brain makes it, and the API only hears of it at the first question."""
    made = subprocess.run([sys.executable, "-B", "-m", "core.api.server.command", "key", "--what", "agent", "--days", "1", "--into", str(here.folder / "agent")], cwd=brain.ROOT,
                          env={**here.environment, "BRAIN_MACHINE_KEY": str(here.folder / "machine")}, capture_output=True, text=True, timeout=60)
    test.assertEqual(made.returncode, 0, made.stderr)
    agent = StandInAgent(lambda method, path, body, key: here.ask(method, path, body, {"Authorization": "Bearer " + key}), (here.folder / "agent").read_text().strip())
    stop = threading.Event()
    at_work = threading.Thread(target=agent.work_until, args=(stop,))
    at_work.start()
    test.addCleanup(at_work.join, 40)
    test.addCleanup(stop.set)


def with_an_agent(test, name, broker):
    """A Brain with the Packages in it and an agent beside it, until the test is over; what it asks outside goes to this Broker. -> the Brain, and Dana, who keeps it"""
    here, server = test.enterContext(brain.whole(name)), served(broker)
    test.addCleanup(server.shutdown)
    (here.folder / "person").write_text("made up for a test, and longer than thirty-two")
    here.environment |= {"BRAIN_BROKER": "http://127.0.0.1:%d" % server.server_port, "BRAIN_BROKER_HUMAN_KEY_FILE": str(here.folder / "person")}
    here.kill(0)
    here.begin_again(0)
    dana = here.sign_in("Dana")
    ByPerson(dana).puts_in(PACKAGES)
    keeper = Caller(dana.account, "browser", fresh=True)
    set_setting(keeper, "models", [A_MODEL])                        # a new Brain offers none, and the Packages say which one they take
    for choice in ("shell.model", "shell.model_by_itself", "shell.listening_model"): set_setting(keeper, choice, A_MODEL["id"])
    an_agent_beside(test, here)
    return here, keeper


@unittest.skipUnless(os.path.isdir(PACKAGES[0]), "BRAIN_PACKAGES names no folder with the Packages")
class WhoPays(unittest.TestCase):
    def setUp(self):
        self.broker = StandInBroker(model=Model())
        here, self.dana = with_an_agent(self, "who_pays", self.broker)
        self.nora = here.sign_in("Nora")

    def presses(self, tool, more=None, **inputs):
        said = self.nora.ask("POST", "/v1/tool", {"name": tool, "inputs": inputs, **(more or {})})
        self.assertEqual(said.status, 200, (tool, said.body))
        return job_of(self.nora, said.body["results"]) if tool == "research" else first_id(said.body["results"])

    def says(self, tool, **inputs):
        node = self.presses("my_model_for_jobs")
        self.presses(tool, {"open": node, "open_rev": self.nora.reads(node).body["rev"]}, **inputs)

    def payer(self): return self.nora.ask("GET", "/v1/payer").body
    def stage(self, job): return self.nora.reads(job).body["body"]["stage"]
    def asked(self): return [said for _, said in self.broker.asked if said["call"] != "spent"]

    def until(self, is_so, what):
        end = time.monotonic() + 45
        while time.monotonic() < end:
            if is_so(): return
            time.sleep(0.2)
        self.fail(what)

    def stays(self, job):
        time.sleep(8)               # longer than the core keeps what the Broker said of the key
        self.assertEqual((self.stage(job), self.asked()), ("waiting", []))

    def test_the_brain_pays_once_they_agreed_and_only_for_what_they_pressed_for(self):
        # no site stands on these companies, so the agent goes by what it finds: a site that is named would be opened, and these are made up
        job = self.presses("research", about=self.presses("add_company", name="Oakfield", domain="", picture="none", not_these=[]), search=WORDS)
        self.assertEqual(self.payer()["why"], "off")
        set_setting(self.dana, "paying_key", THE_KEY)
        self.until(lambda: self.payer().get("why") == "agree", "the key of the Brain is not known")
        self.stays(job)

        self.says("agree_vexa_does", terms=self.payer()["terms"])
        self.assertEqual(self.payer()["by"], "brain")
        self.until(lambda: self.stage(job) == "done", "the job that waited already is not done")
        asked = self.asked()
        self.assertEqual({(said["as"], said["record"], said["for_all"]) for said in asked}, {(self.nora.account, THE_KEY, 50)})
        self.assertEqual([said["args"]["messages"] for said in asked if said["call"] == "web_search"], [[{"role": "user", "content": WORDS}]])

        self.broker.asked.clear()
        theirs = Assistant(self.nora).calls("research", about=self.presses("add_company", name="Larkfield", domain="", picture="none", not_these=[]))
        self.stays(job_of(self.nora, theirs["results"]))                 # an agent asked for it, and no person

        self.broker.full_until = int(time.time()) + 600
        self.until(lambda: self.payer().get("why") == "full", "nobody hears that the day is spent")
        later = self.presses("research", about=self.presses("add_company", name="Elmfield", domain="", picture="none", not_these=[]))
        self.stays(later)
        self.broker.full_until = None
        self.until(lambda: self.stage(later) == "done", "it does not go on the next day")

        self.broker.asked.clear()
        self.says("stop_model_for_jobs")
        self.stays(self.presses("research", about=self.presses("add_company", name="Ashfield", domain="", picture="none", not_these=[])))


if __name__ == "__main__": unittest.main()
