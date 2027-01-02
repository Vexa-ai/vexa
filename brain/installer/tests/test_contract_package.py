"""The installer asks in the form of shared/contracts/package, and understands each of the answers there."""
import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace

from installer import Refused
from installer.pkg import build
from installer.send.brain import in_force, send
from installer.send.bundle import bundle, go_back, put_in, take_out
from installer.tests.notes import A_WORD, WHOLE, is_taken
from installer.to_nodes.check import refuse_misfit
from installer.to_nodes.field import for_who_fills_in
from shared.contracts import examples
from shared.stand.brain import StandInBrain


def written_anew(one):
    """the same Package of a request, by the installer's own code"""
    if "nodes" in one: return put_in(SimpleNamespace(files_kept=one["files"], **{name: said for name, said in one.items() if name not in ("files", "nodes")}), one["nodes"])
    if "back_to" in one: return go_back(one["name"], one["version"], one["back_to"])
    return take_out(one["name"])


def ask(asks, answer):
    """`answer` looks whether what came to the Brain is the question of the example"""
    brain, said, no = StandInBrain(given=asks["given"]), asks["request"], None
    key = None if asks["who"] == "nobody" else brain.key(asks["who"], "Anna")
    try:
        if "in_force" in said: in_force(said["in_force"], brain, key, said["group"])
        else:
            asked = bundle([written_anew(one) for one in said["packages"]], said["group"], said.get("seen"), said.get("only_these", ()), said.get("decided"))
            if "request_id" in said: asked["request_id"] = said["request_id"]
            send(asked, brain, key, seconds=1)
    except Refused as refused: no = refused
    answers = [answer({**asks, "request": one.body}) for one in brain.asked]
    if no and no.reason not in [one["body"].get("reason") for one in answers]: raise no


class TheContract(unittest.TestCase):
    def test_each_question_and_its_answer(self): examples.ask("package", "installer", ask)

    def test_what_a_package_says(self):
        takes = lambda form: lambda value: is_taken(lambda: refuse_misfit("package", form, value, A_WORD))
        examples.run("package", "installer", takes("kind_says"), "kind_says")
        examples.run("package", "installer", takes("link_kind"), "link_kind")
        examples.run("package", "installer", takes("declaration"), "declaration")
        examples.run("package", "installer", takes("setting"), "setting")
        examples.run("package", "installer", lambda said: bool(re.search(for_who_fills_in({"time": said["time"]})["pattern"], said["text"])), "time")

    def test_what_is_made_of_a_folder_is_such_a_request(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "package.py"), "w") as file: file.write(WHOLE)
            made = json.loads(json.dumps(build([folder])))
        self.assertIsNone(examples.fits("package", "package.schema.json#/$defs/request", made))


if __name__ == "__main__": unittest.main()
