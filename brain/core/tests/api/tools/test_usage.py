"""Offline: no database, no server.
  python3 core/tests/api/tools/test_usage.py
It checks that the daily call counts keep KEEP_DAYS days, today included, and drop older days when a new day starts, and that one
day counts at most NAMES_PER_DAY distinct names of calls that failed, a later new one under OTHER, while a tool that ran keeps its name.
"""

import datetime
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.tools import usage
from core.tests import client

C = client.Checks()

today = datetime.datetime.now(datetime.timezone.utc).date()
days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(100)]
usage.COUNTS.clear()
for d in days[1:]:
    usage.COUNTS[("find", d)] = {"calls": 1, "errors": 0, "retries": 0, "lat": {}}
usage.COUNTS[("whoami", days[99])] = {"calls": 1, "errors": 0, "retries": 0, "lat": {}}
if hasattr(usage, "_DAY"): usage._DAY[0] = days[1]                # the counts were last pruned yesterday

usage.count_call("ana", "find", 10, False)
kept = sorted({d for (_, d) in usage.COUNTS})
C.add("after 100 days the counts hold at most 90", len(kept) <= 90, len(kept))
C.add("the 90 days up to today stay", kept == sorted(days[:90]), (kept[:1], kept[-1:]))
C.add("today's call is counted", usage.COUNTS[("find", days[0])]["calls"] == 1)
C.add("an older day goes for every tool", ("whoami", days[99]) not in usage.COUNTS)
usage.count_call("ana", "find", 10, False)
C.add("a second call on the same day counts on", usage.COUNTS[("find", days[0])]["calls"] == 2 and len(usage.COUNTS) == 90)

if hasattr(usage, "NAMES_PER_DAY"): usage.NAMES_PER_DAY = 5
for i in range(50):
    usage.count_call("ana", "made-up-%d" % i, 10, True)
names = {n for (n, d) in usage.COUNTS if d == days[0]}
C.add("one day counts a bounded number of distinct names", len(names) <= 6, len(names))
C.add("a name past the bound is still counted, under one name", sum(v["calls"] for (n, d), v in usage.COUNTS.items() if d == days[0]) == 52)
usage.count_call("ana", "find", 10, False)
C.add("a name already counted today counts on past the bound", usage.COUNTS[("find", days[0])]["calls"] == 3)
usage.count_call("ana", "a-tool-first-run-late", 10, False)
C.add("a tool that ran is counted under its own name past the bound", ("a-tool-first-run-late", days[0]) in usage.COUNTS)

C.done("usage: the daily call counts")
