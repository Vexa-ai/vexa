"""signin_proof_test.py · step 72's step-up with a provider whose id tokens carry no auth_time (signin.step_proof): iat stands for the
sign-in only when the state this server sealed at start() asked for a step-up (el), iat is fresh, not in the future and not before
the step-up began; the auth_time path is unchanged; a refused step-up writes one log line with its reason and no personal data;
GET /v1/whoami says `elevated`. Offline: no database, no network. Placeholder addresses only (example.test).
  python3 core/api/signin_proof_test.py"""
import contextlib, io, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import fid, Checks

C = Checks()


class FakeServer:
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = fid(1)
    ERASED = set()
    @staticmethod
    def erased(p): return False


import signin, signin_callback
signin.S = FakeServer
TMP = tempfile.mkdtemp(prefix="signin-stepup-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
cfg = signin.configure({"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.example.test", "BRAIN_GOOGLE_SECRET_FILE": SECRET,
                        "BRAIN_GOOGLE_ALLOW": "a@example.test", "BRAIN_GOOGLE_HD": "example.test", "BRAIN_GOOGLE_OPERATOR": "a@example.test",
                        "BRAIN_OPERATOR": fid(1), "PANEL_ORIGIN": "https://brain.example.test"})
C.add("config for the test starts", isinstance(cfg, dict), cfg)
_cfg0 = signin.CFG; signin.CFG = cfg
now = int(time.time()); P = fid(77); AGE = signin.STEP_AUTH_AGE


def g(**kw):
    """claims shaped as the provider's id token: no auth_time unless given"""
    return dict({"iss": "https://accounts.google.com", "aud": cfg["client_id"], "sub": "sub77", "email": "a@example.test",
                 "email_verified": True, "hd": "example.test", "iat": now - 5, "exp": now + 3600}, **kw)


# ---- 1. step_proof: no auth_time -----------------------------------------------------------------------------------------------
ok, why, facts = signin.step_proof(g(), el=True, since=now - 30)
C.add("no auth_time, step-up asked (el), fresh iat: proof", ok is True and why == "ok", (ok, why))
C.add("facts: presence and age of auth_time and iat, nothing else", facts == {"auth_time": "absent", "iat": "age 5s"}, facts)
C.add("no auth_time, fresh iat, no step-up asked: no proof (a plain sign-in)", signin.step_proof(g(), el=False)[:2] == (False, "no auth_time"))
C.add("stepped_up keeps its old answer for claims alone (no el): no auth_time, no step-up", signin.stepped_up(g()) is False)
for nm, c, want in (("stale iat", g(iat=now - AGE - 10), "no auth_time, iat stale"),
                    ("iat far in the future", g(iat=now + 3600), "no auth_time, iat in the future"),
                    ("iat just past the clock skew", g(iat=now + signin.STEP_SKEW + 30), "no auth_time, iat in the future"),
                    ("no iat", {k: v for k, v in g().items() if k != "iat"}, "no auth_time, no iat"),
                    ("a text iat", g(iat=str(now)), "no auth_time, no iat"),
                    ("a bool iat", g(iat=True), "no auth_time, no iat")):
    r = signin.step_proof(c, el=True, since=now - 30)
    C.add("no auth_time, el: no proof for %s" % nm, r[:2] == (False, want), r)
r = signin.step_proof(g(iat=now - 200), el=True, since=now - 100)
C.add("no auth_time, el: an iat from before the step-up began (state t) is no proof", r[:2] == (False, "no auth_time, iat before the step-up began"), r)
C.add("no auth_time, el: an iat within the skew of the step-up's start is a proof", signin.step_proof(g(iat=now - 120), el=True, since=now - 100)[0] is True)
C.add("not a dict: no proof", signin.step_proof(None, el=True)[0] is False)

# ---- 2. the auth_time path, unchanged ------------------------------------------------------------------------------------------
C.add("auth_time of just now: proof, el or not", signin.stepped_up({"auth_time": now - 20}) is True and signin.stepped_up(g(auth_time=now - 20), el=True) is True)
for nm, c in (("an old auth_time", g(auth_time=now - AGE - 10)), ("an auth_time far in the future", g(auth_time=now + 3600)),
              ("a text auth_time", g(auth_time=str(now))), ("a bool auth_time", g(auth_time=True)), ("a null auth_time", g(auth_time=None))):
    C.add("auth_time present decides alone: no proof for %s, even with el and a fresh iat" % nm, signin.stepped_up(c, el=True, since=now - 30) is False)
C.add("a stale auth_time says so", signin.step_proof(g(auth_time=now - AGE - 10), el=True)[1] == "auth_time stale")

# ---- 3. the callback, through the real provider_admit (id_claims faked: the token door is not called) --------------------------
_ic, _ap, _aw, _cn, _su = signin_callback.id_claims, signin_callback.admit_person, signin_callback.admit_written, signin.connect_next, signin_callback.state_used


def cb(claims, st_extra, t0=None):
    """one callback with the given id token claims and sealed state -> (session fields, log text)"""
    signin_callback.id_claims = lambda *a: claims
    signin_callback.admit_person = lambda cfg_, c, addr, mode, attach: (P, None, False)
    signin_callback.admit_written = lambda cfg_, c, person, addr, hd, mode, k, bound: (person, addr, hd, mode, None, None)
    signin.connect_next, signin_callback.state_used = (lambda *a: None), (lambda st: False)
    try:
        st = signin.seal(cfg["k_state"], dict({"g": cfg["gen"], "s": "S" * 32, "v": "v", "n": "n", "cb": None, "t": t0 or int(time.time())}, **st_extra))
        class H:
            headers = {"Cookie": "%s=%s" % (cfg["state_cookie"], st)}
            def send(s, stt, obj=None, ctype=None, raw=None, headers=()): s.out = (stt, list(headers))
        h, out = H(), io.StringIO()
        with contextlib.redirect_stdout(out): signin.callback(cfg, h, {"state": ["S" * 32], "code": ["c"]})
        ck = next(v for k, v in h.out[1] if k == "Set-Cookie" and v.startswith(cfg["session_cookie"] + "="))
        return signin.unseal(cfg["k_session"], ck.split("=", 1)[1].split(";")[0]), out.getvalue()
    finally:
        signin_callback.id_claims, signin_callback.admit_person, signin_callback.admit_written, signin.connect_next, signin_callback.state_used = _ic, _ap, _aw, _cn, _su


d, log = cb(g(), {"el": 1})
C.add("callback: el state, allow-list, no auth_time, fresh iat -> stamped and elevated",
      isinstance(d.get("el"), int) and signin.elevated(d, P) is True and log == "", (d, log))
d, log = cb(g(), {})
C.add("callback: no el in the state, fresh iat -> no stamp, and no log line (no step-up was begun)", "el" not in d and log == "", (d, log))
d, log = cb(g(iat=now - AGE - 10), {"el": 1})
C.add("callback: el state, stale iat -> no stamp", "el" not in d, d)
C.add("callback log: the reason and the claims' presence and age", "step-up begun, not given: no auth_time, iat stale (auth_time absent, iat age 3" in log and "mode a" in log, log)
C.add("callback log: no personal data (no address, subject or person id)",
      all(x not in log for x in ("example.test", "sub77", P, "@")), log)
d, log = cb(g(iat=now + 3600), {"el": 1})
C.add("callback: el state, future iat -> no stamp, logged", "el" not in d and "iat in the future" in log, (d, log))
d, log = cb(g(iat=now - 200), {"el": 1}, t0=now - 100)
C.add("callback: el state, iat from before the step-up began -> no stamp", "el" not in d and "before the step-up began" in log, (d, log))
d, log = cb(g(auth_time=now - AGE - 10), {"el": 1})
C.add("callback: el state, stale auth_time, fresh iat -> no stamp (auth_time decides)", "el" not in d and "auth_time stale (auth_time age" in log, (d, log))
d, log = cb(g(auth_time=now - 10), {"el": 1})
C.add("callback: el state, fresh auth_time -> stamped, as before", signin.elevated(d, P) is True and log == "", (d, log))

# open sessions: the step-up's refusal names which of open_may_step_up's checks said no
_ms, _op, _li, _rh = signin.mode_of, signin.invited, signin.listed, signin.role_holder
signin.mode_of, signin.invited = (lambda *a: "c"), (lambda *a: True)
try:
    signin.listed, signin.role_holder = (lambda a, u: False), (lambda p: True)
    d, log = cb(g(), {"el": 1})
    C.add("callback, open session off the invite list and not named -> no stamp, logged as such",
          "el" not in d and "not on the invite list or named" in log and "mode c" in log, (d, log))
    _cs = signin.CFG.get("stepup"); signin.CFG["stepup"] = [P]
    try:
        d, log = cb(g(), {"el": 1})
        C.add("callback, open session named in the settings (named_stepup), off the invite list, holding the role -> stamped",
              isinstance(d.get("el"), int) and log == "", (d, log))
    finally:
        signin.CFG["stepup"] = _cs
    signin.listed, signin.role_holder = (lambda a, u: True), (lambda p: False)
    d, log = cb(g(), {"el": 1})
    C.add("callback, open session not holding the operator's role -> no stamp, logged as role_holder", "el" not in d and "role_holder" in log, (d, log))
    signin.listed, signin.role_holder = (lambda a, u: True), (lambda p: p == P)
    d, log = cb(g(), {"el": 1})
    C.add("callback, open session invited and holding the role, fresh iat -> stamped", isinstance(d.get("el"), int) and log == "", (d, log))
finally:
    signin.mode_of, signin.invited, signin.listed, signin.role_holder = _ms, _op, _li, _rh

# ---- 4. GET /v1/whoami says elevated (a boolean, from server.elevated_for) -----------------------------------------------------
import server as S


class _Cur:
    def execute(s, sql, *a): return s
    def fetchall(s): return []
    def fetchone(s): return None
@contextlib.contextmanager
def _tx(caller): yield _Cur()
_tx0 = S.tx; S.tx = _tx
try:
    S.AGENT.elevated = P
    w = S.whoami(P, {"space": ["0"]})
    C.add("whoami: the stepped-up caller reads elevated true", w.get("elevated") is True, w)
    C.add("whoami: another caller in the same request reads elevated false", S.whoami(fid(78), {"space": ["0"]}).get("elevated") is False)
    S.AGENT.elevated = None
    C.add("whoami: no stamp, elevated false (a boolean, nothing more)", S.whoami(P, {"space": ["0"]}).get("elevated") is False)
finally:
    S.tx = _tx0; S.AGENT.elevated = None
C.add("whoami's door declares elevated among what it answers", "elevated" in next(d for d in S.V1 if getattr(d, "name", None) == "whoami").out
      if hasattr(S, "V1") else True)

signin.CFG = _cfg0
C.done("signin_proof")
