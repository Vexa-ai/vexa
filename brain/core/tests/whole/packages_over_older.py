"""The Packages of now go in over those that ran before, and over what people wrote with them: without a no, and a second time nothing changes. A new Brain cannot
say so: a field that goes without being named as retired is refused only where it stood. BRAIN_PACKAGES names the folder where the Packages lie, and
BRAIN_PACKAGES_BEFORE the folder of those that ran last; without both there is nothing to try."""

import json
import os
import unittest

from a_new_person import PACKAGES, ByPerson

from core.tests import brain
from installer.install import installs
from installer.send.brain import send
from installer.send.bundle import bundle

BEFORE = [os.path.join(os.environ.get("BRAIN_PACKAGES_BEFORE", ""), os.path.basename(one)) for one in PACKAGES]
SOME = {"string": "some", "any": "some", "number": 1, "boolean": True, "array": [], "object": {}}
TIMES = {"day": "2026-12-30", "moment": "2026-12-30T10:00:00Z", "any": "2026-12-30"}


def filled(kind):
    """A Node of this Kind with something in every field it has."""
    return {"kind": kind["name"], **{name: field["values"][0] if field.get("values") else TIMES[field["time"]] if "time" in field else SOME[field["type"]]
                                     for name, field in kind["fields"].items()}}


@unittest.skipUnless(os.path.isdir(PACKAGES[0]) and os.path.isdir(BEFORE[0]), "BRAIN_PACKAGES and BRAIN_PACKAGES_BEFORE do not both name a folder with Packages")
class OverOlder(unittest.TestCase):
    def test_they_go_in_over_the_older(self):
        with brain.whole("packages_over_older") as here:
            keeper, nora = ByPerson(here.sign_in("Dana")), here.sign_in("Nora")
            keeper.puts_in(BEFORE)
            kinds = [json.loads(body) for (body,) in here.owner.execute("SELECT body FROM node WHERE kind = 'Kind' AND ended IS NULL").fetchall()]
            no = [kind["name"] for kind in kinds if nora.write({"op": "make", "body": filled(kind)}).status != 200]
            self.assertLess(len(no), len(kinds) / 2, no)            # some are written by programs alone
            keeper.puts_in(PACKAGES)
            self.assertFalse(send(bundle(installs(PACKAGES, keeper, None)), keeper, None).changes)


if __name__ == "__main__":
    unittest.main()
