"""step 72.3 · an open session that stepped up (signin.elevated) loses its write fence and write budget (server.fenced) for the
stamp's life, and nothing else does: an open session not stepped up, a connector token, another caller. Offline: no database."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import Checks, fid
import server as S

C = Checks()
P, Q = fid(77), fid(78)


def state(limited=None, elevated=None):
    S.AGENT.limited, S.AGENT.elevated = limited, elevated


state(limited=P)
C.add("an open session writing as itself, not stepped up: fenced (budget and open_guard hold)", S.fenced(P) is True)
state(limited=P, elevated=P)
C.add("the same session stepped up (signin.elevated named it): not fenced", S.fenced(P) is False)
state(limited=P, elevated=Q)
C.add("a stamp naming another person lifts nothing: fenced", S.fenced(P) is True)
state(limited=None, elevated=None)
C.add("an allow-list session or a bearer (no limited mark): not fenced, as before", S.fenced(P) is False)
state(limited=P)
S.AGENT.cred = ("c", {"sub": P})      # an MCP connector token: H.caller never sets AGENT.elevated for it
C.add("an MCP connector token of an open person: fenced (connector tokens never step up)", S.fenced(P) is True and S.elevated_for(P) is False)
S.AGENT.cred = None
state(limited=P, elevated=P)
C.add("elevated_for names the stepped-up caller only", S.elevated_for(P) is True and S.elevated_for(Q) is False and S.elevated_for(None) is False)
state()
C.done("open_elevate")
