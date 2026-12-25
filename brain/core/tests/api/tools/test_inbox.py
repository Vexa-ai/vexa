"""Offline: no database, no server.
  python3 core/tests/api/tools/test_inbox.py
It checks that the memory of what each caller was shown keeps at most SHOWN_MAX callers, and that going past it forgets only the
callers shown least recently: a caller shown since keeps its marks, so its items are not new again.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.tools import inbox
from core.tests import client

C = client.Checks()


def block():
    return [{"title": "Due", "more": False, "items": [{"id": "a", "rev": 1}, {"id": "b", "rev": 2}]}]


def new_ids(key):
    out, _ = inbox.marked(key, block())
    return sorted(item["id"] for one in out for item in one["items"] if item["new"])


inbox._SHOWN.clear()
inbox.SHOWN_MAX = 3
for k in ("ana", "ben", "cy"):
    C.add("a first reply marks every item new: %s" % k, new_ids((k, (), None)) == ["a", "b"])
C.add("within the bound a caller keeps its marks", new_ids(("ana", (), None)) == [])
for k in ("dan", "eve"):
    new_ids((k, (), None))
C.add("past the bound the memory holds SHOWN_MAX callers", len(inbox._SHOWN) == 3, list(inbox._SHOWN))
C.add("past the bound a caller shown recently keeps its marks", new_ids(("dan", (), None)) == [] and new_ids(("ana", (), None)) == [],
      list(inbox._SHOWN))
C.add("past the bound the callers shown least recently are forgotten", ("ben", (), None) not in inbox._SHOWN
      and ("cy", (), None) not in inbox._SHOWN, list(inbox._SHOWN))
C.add("a forgotten caller's items are new again", new_ids(("ben", (), None)) == ["a", "b"])

C.done("inbox: what each caller was shown")
