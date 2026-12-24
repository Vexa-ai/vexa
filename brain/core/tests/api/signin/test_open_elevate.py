"""step 72.3 · an open session that stepped up (signin.elevated) loses its write fence and write budget (server.fenced) for the
stamp's life, and nothing else does: an open session not stepped up, a connector token, another caller. Offline: no database."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import context
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys

C = client.Checks()
P, Q = keys.fid(77), keys.fid(78)


def state(limited=None, elevated=None):
    context.AGENT.limited, context.AGENT.elevated = limited, elevated


state(limited=P)
C.add("an open session writing as itself, not stepped up: fenced (budget and open_guard hold)", context.fenced(P) is True)
state(limited=P, elevated=P)
C.add("the same session stepped up (signin.elevated named it): not fenced", context.fenced(P) is False)
state(limited=P, elevated=Q)
C.add("a stamp naming another person lifts nothing: fenced", context.fenced(P) is True)
state(limited=None, elevated=None)
C.add("an allow-list session or a bearer (no limited mark): not fenced, as before", context.fenced(P) is False)
state(limited=P)
context.AGENT.cred = ("c", {"sub": P})      # an MCP connector token: H.caller never sets AGENT.elevated for it
C.add("an MCP connector token of an open person: fenced (connector tokens never step up)", context.fenced(P) is True and context.elevated_for(P) is False)
context.AGENT.cred = None
state(limited=P, elevated=P)
C.add("elevated_for names the stepped-up caller only", context.elevated_for(P) is True and context.elevated_for(Q) is False and context.elevated_for(None) is False)
state()
C.done("open_elevate")
