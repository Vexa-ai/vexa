"""Every Step in the examples of the contract is done here, with the words the contract has for it, and a Fact is written as the contract has it."""

import unittest
from unittest import mock

from core.api.language import step as steps
from core.api.language import tool_step
from core.api.language.automation import check_automation
from core.api.language.tool import check_tool
from core.api.nodes import picture
from core.api.request.forms import BROKER
from core.api.steps import map as mapped
from core.api.steps import one_step
from core.api.steps.tests.small_brain import ANNA, GRANT, RUN, SmallBrain, a_grant, automation, id_of, so_far, tool
from shared.contracts import examples

TASK, GROUP, OWN = id_of(20), id_of(30), id_of(31)
COMES = {"id": "event-1", "summary": "Plans"}                      # what the service says


class TheContract(unittest.TestCase):
    def setUp(self):
        self.brain = brain = SmallBrain()
        self.enterContext(brain.in_place())
        self.enterContext(mock.patch.dict(one_step.ONLY_TOOL, {name: mock.create_autospec(door, return_value={}) for name, door in one_step.ONLY_TOOL.items()}))
        self.enterContext(mock.patch.object(picture, "read_from", return_value={"content": "", "content_type": "image/png"}))
        mappings = {one.title: one.value for one in examples.of("language", "mapping")}
        brain.add(1, {"kind": "Identity", "automation": RUN})
        brain.add(2, {"kind": "User"})
        brain.add(20, {"kind": "Task", "state": "waiting", "sort": "plain", "day": "monday", "text": "why not"})
        brain.add(50, {"kind": "Connection", "name": "stars", "auth": "person"}, trusted=True)
        brain.add(51, {"kind": "Connection", "name": "calendar", "auth": "person"}, trusted=True)
        collections = {name: {"kind": "Collection"} for name in ("tasks:tasks", "tasks:weeks", "tasks:meetings", "tasks:calls")}
        for n, (name, body) in enumerate({**collections, "tasks:group": {"kind": "Group"}, "m:7": {"kind": "Meeting"},
                                          "tasks:stars": mappings["a list becomes Facts"], "tasks:came": mappings["one thing"]}.items()):
            brain.names[name] = brain.add(60 + n, body, trusted=body["kind"] == "Mapping")
        brain.grant = a_grant()
        brain.answers(
            core_own_collection=[OWN], core_my_group=[GROUP], core_group_of_their_own=[GROUP],
            core_read_nodes=lambda ids, wants: [(brain.text(ids[0]),)],
            core_like=[], core_same=[], core_answer_of=[None])

    def work(self, trigger):
        """What a run may read: each word that an example reads is there."""
        first = trigger[0] if isinstance(trigger, list) else trigger
        node = ANNA if first.get("for_each", {}).get("kind") == "User" else TASK
        fact = {"kind": "hook", "event_id": "event-1", "person": ANNA, "meeting": "7", "body": COMES}
        return so_far(node=node, rev=1, record=self.brain.nodes[TASK]["body"], fact=fact, fact_from={"id": 1, "source": "broker:stars", "by": BROKER},
                      trigger={"person": ANNA, "grant": GRANT}, each={"id": TASK, "record": {}})

    def automation(self, said):
        """Is it well written, and is each of its Steps done? A Step that is refused, or that writes nothing, stops the test."""
        if check_automation(said): return False
        work = self.work(said["trigger"])
        for step in said["steps"] + [one["step"] for one in said.get("on_fail", [])]:
            self.brain.service, before = [{"items": [COMES], "count": 3}], len(self.brain.writes)
            did = one_step.do_step(steps.alone(step), work, automation())
            only_asks = step["op"] == "require" or step["op"] == "ask_service" and "mapping" not in step
            self.assertTrue(did["state"] == "done" and (only_asks or len(self.brain.writes) > before), step)
            if "save_as" in step: work["steps"][step["save_as"]] = did["answer"]
        return True

    def tool(self, said):
        if check_tool(said): return False
        who, work = tool(), so_far(node=TASK, rev=1, record=self.brain.nodes[TASK]["body"], inputs={"why": "not", "task": TASK, "code": "a-town", "address": "https://pictures.example/a.png"})
        for step in said["steps"]:
            did = one_step.do_step(steps.alone(step), work, who)
            self.assertEqual(bool(who["gather"]), not tool_step.reads(step), step)
            work["made"] += did["made"]
            if "save_as" in step: work["steps"][step["save_as"]] = did["answer"]
        return True

    def test_each_step_of_an_automation(self): self.assertGreater(examples.run("language", "core/api/steps", self.automation, "automation"), 0)
    def test_each_step_of_a_tool(self): self.assertGreater(examples.run("language", "core/api/steps", self.tool, "tool"), 0)

    def test_the_fact_a_mapping_keeps(self):
        def writes(fact):
            said, source = fact["body"], {"connection": fact["source"].partition(":")[2], "asked": fact["body"]["request_id"]}
            wrote = mapped._Writer(said["mapping"], {}, so_far(), automation(), source)._fact({"unread": said.get("skipped", [])}, said["fields"], TASK)
            return {"source": wrote["source"], "body": wrote["body"]} == fact
        self.assertGreater(examples.run("fact", "core/api/steps", writes, "mapped"), 0)

    def test_there_is_a_step_for_each_word(self):
        self.assertEqual(set(steps.STEPS), set(one_step.BOTH) | set(one_step.ONLY_AUTOMATION))
        self.assertEqual(set(tool_step.READS), set(one_step.ONLY_TOOL))


if __name__ == "__main__": unittest.main()
