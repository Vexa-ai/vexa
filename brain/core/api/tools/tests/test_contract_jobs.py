"""The contract jobs, the side that gives: what waits, a key for one job, and what is said beside what a job hears. The Nodes and the database are stand-ins."""

import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from core.api.request import outside
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.tools import job_form, payer, taking_jobs
from shared.contracts import examples
from shared.stand.database import StandInDatabase

JOBS = {one.title: one.value for one in examples.of("jobs", "job") if one.taken}
PAGE, NOTES = JOBS["a job that ends by itself"], JOBS["a job that lasts: it listens"]
ANNA, MEETING = PAGE["for"], NOTES["follows"]["node"]
AGENT, PROGRAM = Caller(None, "agent"), Caller("00000011-0000-4000-8000-000000000011", "program", acts_for=ANNA)
NOW = datetime(2030, 1, 1, 9, tzinfo=timezone.utc)

ENDS = {"field": "stage", "values": ["ended", "failed"]}
COMMON = {"kind": "MadeUpWork", "waits": {"field": "stage", "value": "waiting", "ends": ["done"]}, "asked": {"field": "asked", "kind": "MadeUpAsked"},
          "said": {"kind": "MadeUpSaid", "asked": "asked", "allowed": "allowed"}, "title": "title", "how": "how", "about": "about",
          "rules": PAGE["rules"], "tools": PAGE["tools"], "most_cents": "most_cents", "search": "search",
          "model": {"name": "model", "connection": "connection", "consent": "consent",
                    "for_automations": {"kind": "MadeUpChoice", "name": "small", "connection": "connection", "consent": "consent", "most_cents": "most"}}}
WORK = {
    "work:plain": COMMON,
    "work:notes": {**COMMON, "follows": {"link": "follows", "hear": "meeting_words", "over_when": ENDS},
                   "listens": {**{name: said for name, said in NOTES["listens"].items() if name != "at_most_every"}, "live": "live", "most_cents": "made-up.live"}},
}


def written(job, asked, **more): return {"stage": "at_work", "about": job["about"], "asked": asked, **more}


def asked_for(job, **more):
    """What was asked for with a job of the examples"""
    return {"title": job["title"], "how": job["how"], "model": job["model"]["name"], "connection": job["model"]["connection"], "consent": 1, "most_cents": job["most_cents"], **more}


NODES = {
    PAGE["node"]: written(PAGE, "page-asked"), "page-asked": asked_for(PAGE), MEETING: {"stage": "live"},
    NOTES["node"]: written(NOTES, "notes-asked", follows=MEETING), "notes-asked": asked_for(NOTES, live=True),
}


class Work(StandInDatabase):
    """What the functions of core/sql/work answer."""
    by_grant = None                 # who asked: the person themselves; a Grant, when it was an Automation
    said = None                     # what the person said of it in the middle

    def core_waiting_jobs(self, kinds, one=None, most=1):
        if self.acted[-1].through == "program" and one is None: return []           # its person lets it only look
        if one is not None and one.startswith("00000010"): return []
        return [{"node": one or PAGE["node"], "rev": 1, "title": PAGE["title"], "account": ANNA, "by_grant": self.by_grant, "asked": 1, "asked_at": NOW}]

    def core_new_session(self): return ["s"]

    def core_take_job(self, session, node, rev, terms): return [{"until": NOW, "place": None, "micro_usd": 0}]

    def core_session_of(self, session): return [{"job": session, "said": self.said}]

    def terms(self): return self.was_asked("core_take_job")[-1]["terms"]


class Given(unittest.TestCase):
    def setUp(self):
        self.database, self.nodes, self.unseen = Work(), json.loads(json.dumps(NODES)), ()
        outside.use(outside.Outside(database=self.database, clock=NOW.timestamp))
        self.nodes |= {"%08d-0000-4000-8000-%012d" % (n, n): written(PAGE, "page-asked") for n in (8, 9, 12)}
        self.token = self.put("make_token", return_value="made-up")
        self.put("read_lines", job_form, side_effect=self.read_lines)
        self.put("in_force.declared", job_form, return_value=WORK)
        self.put("in_force.declared_by", job_form, return_value={})
        given = {"agent_silent_minutes": 60, "lasting_job_silent_minutes": 5, "job_longest_hours": 24, "listening_asks_seconds": 10,
                 "models": [{"id": name} for name in ("a-small-model", *(job["model"]["name"] for job in (PAGE, NOTES)))]}
        self.put("settings.value_of", side_effect=lambda key: self.fail("a Setting may be asked of the database anew, so never inside a write: %s" % key) if self.database.writing else given[key])
        self.put("settings.values", job_form, return_value={"made-up.live": 10})
        self.put("payer.can_pay", return_value=None)
        self.put("read.get_node", job_form, side_effect=self.get_node)
        self.put("read.get_nodes", job_form, side_effect=lambda caller, ids, wants: {"nodes": [{"body": self.nodes[id]} for id in ids if id in self.nodes]})

    def put(self, name, file=taking_jobs, **how):
        *part, door = name.split(".")
        patch = mock.patch.object(getattr(file, part[0]) if part else file, door, **how)
        self.addCleanup(patch.stop)
        return patch.start()

    def get_node(self, caller, node, wants):
        if "facts" in wants["pieces"]: return self.nodes[node]
        return {"kind": "MadeUpWork", "rev": 1, "body": self.nodes[node]} if "body" in wants["pieces"] else {"links": []}

    def read_lines(self, base, nodes, wants):
        if not wants: return {node: None for node in nodes if node not in self.unseen}
        self.database.asked.append(("how", nodes, None))
        return {node: SimpleNamespace(body=json.dumps(self.nodes[node])) for node in nodes}

    def test_contract_jobs(self):
        no = {"00000008": Refusal(409, "taken", "Another agent has it."), "00000009": Refusal(409, "over", "It is over."),
              "00000012": Refusal(403, "not_allowed", "Somebody would see it who may not.")}

        not_let_in = {"nobody": {"status": 401, "body": {"reason": "sign_in", "error": "Sign in."}},         # the server says it (server/addresses.py), before it comes here
                      "job": {"status": 403, "body": {"reason": "not_here", "error": "This address is not for this key or login."}}}

        def take(session, node, rev, terms):
            if node[:8] in no: raise no[node[:8]]
            return [{"until": NOW, "place": None, "micro_usd": 0}]

        def ask(asks):
            if asks["who"] in not_let_in: return not_let_in[asks["who"]]
            caller = {"agent": AGENT, "program": PROGRAM}[asks["who"]]
            try:
                if asks["method"] == "GET": return {"status": 200, "body": taking_jobs.waiting_work(caller)}
                return {"status": 201, "body": taking_jobs.key_for(caller, asks["body"]["node"])}
            except Refusal as refused: return {"status": refused.status, "body": refused.answer()}

        with mock.patch.object(self.database, "core_take_job", take): examples.run("jobs", "core/api/tools", ask, "exchange")

    def test_a_program_never_gets_the_model_its_person_pays_for(self):
        self.assertIsNone(taking_jobs.key_for(PROGRAM, PAGE["node"])["job"]["model"])
        self.assertIsNone(self.token.call_args.args[1]["model"])
        self.assertEqual(self.token.call_args.args[1]["by"], PROGRAM.account)

    def test_what_not_everybody_there_sees_goes_to_no_agent(self):
        """It works in the Group of the job, and the title of what only its person sees would come to all there."""
        for unseen in ("page-asked", PAGE["about"][0]):
            self.unseen = (unseen,)
            with self.assertRaises(Refusal) as no: taking_jobs.key_for(AGENT, PAGE["node"])
            self.assertEqual((no.exception.status, no.exception.why), (409, "refused"))
        self.token.assert_not_called()

    def test_the_job_of_an_automation_is_paid_only_by_what_the_person_said_themselves(self):
        """Not by what was asked for with the job, and not by what an agent wrote for them."""
        last = {"source": "core", "by": ANNA, "body": {"op": "node.edit", "hand": "press", "rev": 3}}
        chosen = {"rev": 3, "body": {"small": "a-small-model", "connection": PAGE["model"]["connection"], "consent": 2, "most": 7}, "facts": [last]}
        self.nodes["choice"] = chosen
        found = self.put("find", payer, return_value={"nodes": [{"id": "choice", "owner": ANNA}, {"id": "of-another", "owner": "somebody"}]})
        with mock.patch.object(self.database, "by_grant", "g"):
            job = taking_jobs.key_for(AGENT, PAGE["node"])["job"]
            self.assertEqual((job["model"]["name"], job["most_cents"]), ("a-small-model", 7))
            self.assertEqual(self.token.call_args.args[1]["model"]["consent"], 2)
            self.database.asked.clear()
            by_an_agent, none, two = {**chosen, "facts": [{**last, "body": {"op": "node.edit", "rev": 3}}]}, [], [{"id": "choice", "owner": ANNA}] * 2
            forgotten = {**chosen, "rev": 4}                            # an agent wrote the fourth, and the Kind keeps no Fact of it any more
            for choice, nodes in ((by_an_agent, two[:1]), (forgotten, two[:1]), (chosen, none), (chosen, two)):
                self.nodes["choice"], found.return_value = choice, {"nodes": nodes}
                with self.assertRaises(Refusal) as no: taking_jobs.key_for(AGENT, PAGE["node"])
                self.assertEqual((no.exception.status, self.database.was_asked("core_take_job")), (409, []))

    def test_what_a_pressed_job_does_not_say_the_person_said_beforehand(self):
        """The model goes as a whole: a job that names half of one gets no other half from elsewhere."""
        last = {"source": "core", "by": ANNA, "body": {"op": "node.edit", "hand": "press", "rev": 3}}
        self.nodes["choice"] = {"rev": 3, "body": {"small": "a-small-model", "connection": "of-the-choice", "consent": 2, "most": 7}, "facts": [last]}
        self.put("find", payer, return_value={"nodes": [{"id": "choice", "owner": ANNA}]})
        job, own = self.nodes["page-asked"], (PAGE["model"]["name"], PAGE["most_cents"])

        def given():
            job = taking_jobs.key_for(AGENT, PAGE["node"])["job"]
            return job["model"]["name"], job["most_cents"]

        self.assertEqual(given(), own)
        job["most_cents"] = None
        self.assertEqual(given(), (own[0], 7))
        job |= {"model": "", "connection": None, "consent": None, "most_cents": own[1]}
        self.assertEqual(given(), ("a-small-model", own[1]))
        job["model"] = own[0]
        with self.assertRaises(Refusal): given()

    def test_the_brain_pays_for_whoever_has_no_model_and_agreed_by_their_own_press(self):
        """Never for one that names a model, nor by the word of an agent, and by the model and the limit of the whole Brain."""
        pressed = {"source": "core", "by": ANNA, "body": {"op": "node.edit", "hand": "press", "rev": 3}}
        by_an_agent, own = {**pressed, "body": {"op": "node.edit", "rev": 3}}, {"small": "a-small-model", "connection": "her-own", "consent": 2, "most": 7}
        terms = {"agreed": "agreed", "terms": 1, "name": "made-up.model", "name_by_itself": "made-up.small", "most_cents": "made-up.most"}
        plain = {**COMMON, "model": {**COMMON["model"], "for_automations": {**COMMON["model"]["for_automations"], "brain_pays": terms}}}
        self.put("in_force.declared", job_form, return_value={"work:plain": plain})
        self.put("settings.values", job_form, return_value={"made-up.model": PAGE["model"]["name"], "made-up.small": "a-small-model", "made-up.most": 50})
        self.put("find", payer, return_value={"nodes": [{"id": "choice", "owner": ANNA}]})
        pays, job = self.put("payer.can_pay", return_value="of-the-brain"), self.nodes["page-asked"]

        def paid(body, fact=pressed):
            self.nodes["choice"] = {"rev": 3, "body": body, "facts": [fact]}
            try: taking_jobs.key_for(AGENT, PAGE["node"])
            except Refusal as no: return no.why
            model = self.token.call_args.args[1]["model"]
            return model["connection"], model["name"], model.get("for_all")

        self.assertEqual(paid({"agreed": 1}), (PAGE["model"]["connection"], PAGE["model"]["name"], None))        # the job itself names one
        job |= {"model": "", "connection": None, "consent": None, "most_cents": 9999}
        self.assertEqual(paid({"agreed": 1}), ("of-the-brain", PAGE["model"]["name"], 50))
        self.assertEqual(paid({"agreed": 1, **own})[0], "her-own")
        for body, fact in (({"agreed": 1}, by_an_agent), ({"agreed": 2}, pressed), ({}, pressed)): self.assertEqual(paid(body, fact), "refused")
        with mock.patch.object(self.database, "by_grant", "g"):
            self.assertEqual(paid({"agreed": 1}), ("of-the-brain", "a-small-model", 50))
            self.assertEqual(paid({}), "refused")
        pays.return_value = None                                    # no key, switched off, or the day is full
        self.assertEqual(paid({"agreed": 1}), "refused")

    def test_a_job_whose_model_is_no_longer_offered_gets_no_other(self):
        self.nodes["page-asked"]["model"] = "an-older-model"
        with self.assertRaises(Refusal) as no: taking_jobs.key_for(AGENT, PAGE["node"])
        self.assertEqual((no.exception.status, self.database.was_asked("core_take_job")), (409, []))

    def test_a_job_without_a_model_waits_for_an_agent_that_has_its_own(self):
        self.nodes["page-asked"]["connection"] = None
        with self.assertRaises(Refusal): taking_jobs.key_for(AGENT, PAGE["node"])
        self.assertIsNone(taking_jobs.key_for(PROGRAM, PAGE["node"])["job"]["model"])

    def test_a_job_says_that_it_has_to_change_what_it_is_about(self):
        self.put("in_force.declared", job_form, return_value={"work:plain": {**COMMON, "changes_it": "changes_it"}})
        self.assertNotIn("changes_it", taking_jobs.key_for(AGENT, PAGE["node"])["job"])
        self.nodes["page-asked"]["changes_it"] = True
        self.assertIs(taking_jobs.key_for(AGENT, PAGE["node"])["job"]["changes_it"], True)

    def test_a_job_that_listens_says_how_and_for_how_much(self):
        self.assertEqual(taking_jobs.key_for(AGENT, NOTES["node"])["job"]["listens"], NOTES["listens"])
        self.assertEqual(self.database.terms()["last_stage"]["node"], MEETING)       # the key does not end with it: the last words are still to be read

    def test_how_it_is_done_is_read_once_the_job_is_taken(self):
        """So it is read as whoever has the job sees it: in the one Group the job works in."""
        taking_jobs.key_for(AGENT, PAGE["node"])
        self.assertEqual([function for function, *_ in self.database.asked[-2:]], ["core_take_job", "how"])

    def test_a_chat_is_held_to_the_same_but_not_to_who_asked(self):
        taking_jobs.key_for(AGENT, NOTES["node"])
        terms = {name: value for name, value in self.database.terms().items() if name not in ("asked", "paid")}
        self.assertEqual(taking_jobs.terms_in_chat(Caller(ANNA, "browser", session="a-chat"), NOTES["node"]), terms)

    def test_beside_what_is_heard_stands_whether_it_is_over_and_whether_anything_is_written_before(self):
        listens = Caller(ANNA, "job", session=NOTES["node"])                # this stand-in of a session is called by its job
        said = lambda: taking_jobs.beside_heard(listens, "meeting_words")
        self.assertEqual(said(), {"over": False, "live": True})
        self.nodes[MEETING]["stage"] = "ended"
        with mock.patch.object(self.database, "said", {"live": False}): self.assertEqual(said(), {"over": True, "live": False})      # the person switched it off in the middle
