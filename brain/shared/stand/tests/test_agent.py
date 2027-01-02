"""The stand-in agent keeps the contract jobs: what it asks is of the form, and so is what it asks a model."""

import unittest

from shared.contracts import examples
from shared.stand.agent import StandInAgent
from shared.stand.brain import StandInBrain
from shared.stand.model import StandInModel
from shared.stand.people import id_of

PAGE, NOTES = id_of("Page job"), id_of("Notes job")
NOTE = {"calls": "write_note", "inputs": {"title": "Promised", "text": "The drawings, on Friday."}}


class Agent(unittest.TestCase):
    def does(self, *turns, press=(PAGE,)):
        model = StandInModel(turns)
        brain = StandInBrain(model)
        for job in press: brain.press(job)
        agent = StandInAgent(brain.ask, brain.key("agent"))
        return agent.does_what_waits(), brain, model, agent

    def test_it_writes_what_the_model_says_and_ends_the_job(self):
        did, brain, model, _ = self.does(NOTE, {"says": "Wrote it down."})
        self.assertEqual((did, brain.jobs.jobs[PAGE].ended, brain.jobs.jobs[PAGE].line), (1, "done", "Wrote it down."))
        self.assertEqual([note["body"]["title"] for note in brain.jobs.notes.values()], ["Promised"])
        for asked in model.asked: self.assertIsNone(examples.fits("broker", "inference.schema.json#/$defs/rounds", asked["messages"]))

    def test_without_an_answer_of_the_model_the_job_waits_again(self):
        did, brain, *_ = self.does({"refuses": "no_payer"})
        self.assertEqual((did, brain.jobs.jobs[PAGE].ended, [one["node"] for one in brain.jobs.waiting(0)["jobs"]]), (0, None, [PAGE]))

    def test_one_that_lasts_it_leaves_to_others(self):
        did, brain, model, agent = self.does(press=(NOTES,))
        self.assertEqual((did, agent.does_what_waits(), brain.jobs.jobs[NOTES].ended, model.asked), (0, 0, None, []))


if __name__ == "__main__": unittest.main()
