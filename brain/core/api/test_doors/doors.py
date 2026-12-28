"""The test doors as the server answers them: /api/auth/test/* and the /v1 test-account doors. server/routes.py alone imports this
file; whether a person is a test person is answered in signin/test_people.py.
They are mounted only where a stand asks for them (BRAIN_TEST_DOORS=1); anywhere else every one answers 404 «no such call», as a door
that does not exist, before a body is read or anything is made."""
import os

from core.api.request import errors

from core.api.signin import config
from core.api.signin import session
from core.api.test_doors import accounts_for_tests
from core.api.test_doors import end_to_end_person


def mounted():
    """whether this server serves the test doors: only a stand that asks for them"""
    return os.environ.get("BRAIN_TEST_DOORS") == "1"


def _mounted():
    if not mounted(): raise errors.Fail(404, "no such call")


class TestDoors:
    def auth_test(s, m, p, q):   # /api/auth/test/*: enter's page (GET) and its press, the rest by POST from this site
        _mounted()
        cfg = config.CFG
        if not cfg: return s.at_api(m, p, q)
        want = m if p == "/api/auth/test/enter" and m in ("GET", "POST") else "POST"
        if session.refused(s, m, want, session.OWN): return None
        if p == "/api/auth/test/enter" and m == "GET": return accounts_for_tests.test_redeem(cfg, s, q)
        if not session.same_site_write(cfg, s): return s.send(403, {"error": "this needs this site's own Origin"}, headers=session.OWN)
        return accounts_for_tests.test_door(cfg, s, p, q)
    def v_test_new(s, m, parts, q, me): _mounted(); a, rid, dry = s.wbody(); s.no_dry(dry); return s.send(201, accounts_for_tests.test_new(a, rid))   # from the owner's own credential
    def v_test_list(s, m, parts, q, me): _mounted(); return s.send(200, accounts_for_tests.test_accounts())
    def v_test_enter(s, m, parts, q, me): _mounted(); a, rid, dry = s.wbody(); s.no_dry(dry); return s.send(200, accounts_for_tests.test_enter(parts[1], rid))


def start():
    """the end-to-end test people's hour, once config.CFG is set: off unless this deployment names their owner"""
    return end_to_end_person.sweeper(config.CFG)
