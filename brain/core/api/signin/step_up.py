"""A fresh sign-in that opens the operator's own actions for a short time."""

import time

from core.api.records import keys
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import attach
from core.api.signin import config

# ---- the operator's role holds its rights only stepped up ------------------------------------------------------------------------
STEP_AUTH_AGE = 300   # the provider's proof of a re-authentication (auth_time, else iat: step_proof) at most this old when the step-up's code comes back
STEP_SKEW = 60        # seconds of clock difference with the provider allowed in a proof's time


def _when(c, k):
    v = c.get(k)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def step_proof(c, el=False, since=None):
    """the verified id token proves a re-authentication just now -> (True, "ok", facts) or (False, why, facts). facts: the presence
    and age of auth_time and iat, in seconds (no personal data), for the log line callback writes when a step-up is refused.

    1. auth_time present (OIDC Core 3.1.2.1, requested with max_age): it alone decides: an integer of the last
       STEP_AUTH_AGE seconds, at most STEP_SKEW in the future. A stale auth_time is a refusal, never a fall back to iat.
    2. auth_time absent: the declared provider's id tokens do not carry it (its discovery document lists no auth_time in
       claims_supported and its auth door documents no max_age), so with it case 1 never holds. Then iat stands for the sign-in, only
       when `el`: the callback's state was sealed by this server at start() with el=1, and start() sends every such sign-in with
       prompt=login and max_age=0 (the state is sealed server-side and bound to the callback's state parameter, so a browser cannot
       add el to a plain sign-in); iat of the last STEP_AUTH_AGE seconds, at most STEP_SKEW in the future, and not before the
       step-up began (`since`, the state's t, less STEP_SKEW). A token minted before the step-up began is never its proof.

    What case 2 proves, and what it does not. iat says the provider minted this token for our client just now, for this account, at
    the end of a sign-in this server began as a step-up; prompt=login is what has the provider require the password, and prompt
    travels in the browser's URL. So a thief holding the session cookie elsewhere still cannot step up (it needs the account's live
    provider session as well), but someone at the same browser with a live provider session could take prompt=login off the URL
    and step up without typing the password. auth_time (case 1) would close that, and nothing weaker than it is accepted where the
    provider sends it. That provider puts no signed re-authentication proof in its id token (no auth_time, amr or acr), so with it the
    choice is iat or no step-up at all; iat bounded to STEP_AUTH_AGE, after the step-up began, for a stamp that lasts
    FRESH_SECONDS and is never renewed, is chosen. No el (a plain sign-in) and no auth_time: no step-up."""
    if not isinstance(c, dict): return False, "no claims", {}
    now = int(time.time()); at, ia = _when(c, "auth_time"), _when(c, "iat")
    facts = {"auth_time": "absent" if at is None else "age %ds" % (now - at), "iat": "absent" if ia is None else "age %ds" % (now - ia)}
    if "auth_time" in c:
        if at is None: return False, "auth_time not an integer", facts
        return (True, "ok", facts) if now - STEP_AUTH_AGE <= at <= now + STEP_SKEW else (False, "auth_time stale", facts)
    if not el: return False, "no auth_time", facts
    if ia is None: return False, "no auth_time, no iat", facts
    if ia > now + STEP_SKEW: return False, "no auth_time, iat in the future", facts
    if ia < now - STEP_AUTH_AGE: return False, "no auth_time, iat stale", facts
    if isinstance(since, int) and not isinstance(since, bool) and ia < since - STEP_SKEW: return False, "no auth_time, iat before the step-up began", facts
    return True, "ok", facts


def stepped_up(c, el=False, since=None):
    """step_proof's verdict alone"""
    return step_proof(c, el, since)[0]


class StepState(list):
    """callback's `fresh` for provider_admit: a list (provider_admit appends stepped_up's verdict) that also carries what the state
    sealed (el: el in the state; since: its t) and, after provider_admit, step_proof's why and facts for the log"""
    def __init__(s, el, since): super().__init__(); s.el, s.since, s.why, s.facts = el, since, None, {}


def step_refused(fresh, mode, may):
    """the one log line of a step-up begun (el in the state) and not given: why, with no personal data (no address, subject or
    person): the provider's proof (step_proof's why, the presence and age of auth_time and iat), or the person's standing (an open
    session off the invite list, or not holding the operator's role: role_holder)"""
    if fresh != [True]: why = getattr(fresh, "why", None) or "no fresh re-authentication"
    elif mode == "c": why = may
    else: why = "mode %s may not step up" % mode
    f = getattr(fresh, "facts", {}) or {}
    print("signin: step-up begun, not given: %s (auth_time %s, iat %s, mode %s)" % (why, f.get("auth_time", "unknown"), f.get("iat", "unknown"), mode), flush=True)


def elevated(d, me):
    """the sealed session fields d of this request's cookie (already live for me: session_caller) carry a live step-up
    stamp: a session of me, signed in directly (never a test person's, never paired with a code), whose sign-in at
    signin_path()?elevate=1 got the provider's fresh re-authentication (stepped_up) and sealed el = that sign-in + FRESH_SECONDS. The
    stamp is never renewed: a later request past it acts as a normal person; a new step-up is a new sign-in. The session is an
    allow-list one (m "a"), or an open one (m "c") that may step up (open_may_step_up, read again on every request, so taking away
    the invitation or the group membership ends the step-up at once). The database decides
    the rest: core_is_operator holds only for a member of operator:group"""
    if not isinstance(d, dict) or d.get("m") not in ("a", "c") or d.get("pp") or d.get("t") or d.get("i") or d.get("p") != me: return False
    el, x = d.get("el"), d.get("x")
    if not isinstance(el, int) or isinstance(el, bool) or not isinstance(x, int) or isinstance(x, bool) or not config.CFG: return False
    signed = x - config.CFG["seconds"]                                        # when this session was signed in (callback: x = then + seconds)
    if not time.time() < el <= signed + attach.FRESH_SECONDS: return False
    return d["m"] == "a" or open_may_step_up(me, d.get("e"), d.get("u"))   # the open checks read the database: only for a live stamp


def open_may_step_up(p, addr, sub):
    """an open person p may step up only when the operator put its own address or subject on the invite list (listed), or its settings
    name p (named_stepup), and it is a member of the operator's group at any depth (role_holder). A self-signed-up person, not invited
    or not in the group, never does. Any fault: False (each check fails closed)"""
    return open_why(p, addr, sub) is None


def open_why(p, addr, sub):
    """open_may_step_up's checks in its order: None when it may, else which one refused (for step_refused's log line)"""
    if not isinstance(p, str): return "open_may_step_up false: no person"
    if not (named_stepup(p) or admit.listed(addr, sub)): return "open_may_step_up false: not on the invite list or named"
    if not role_holder(p): return "open_may_step_up false: role_holder (not in the operator's group)"
    return None


def named_stepup(p):
    """person p is one the operator's own settings name (cfg stepup, config.cfg_stepup). Any fault: False"""
    return isinstance(p, str) and bool(config.CFG) and p.strip().lower() in (config.CFG.get("stepup") or [])


def kind_ok(d, m):
    """a sign-in of kind m may be added to the person of session d: the same kind; or an allow-list sign-in added to an
    open person whose own address or subject the operator put on its invite list (listed), so the person who holds the operator's
    role keeps the personal account it signed up with and also signs in as itself through its team address. Never the other way
    (an open sign-in never joins an allow-list person), never a test or paired session (pair_approver refuses those first). The open
    person must also be a member of the operator's group (role_holder): the invite list alone lifts no invitee's open fence.
    Never to a person of an added provider: its person is reached through its own issuer alone"""
    if d.get("i"): return False
    if d.get("m") == m: return True
    return d.get("m") == "c" and m == "a" and admit.listed(d.get("e"), d.get("u")) and role_holder(d.get("p"))


def role_holder(p):
    """person p holds the operator's role (a live member of its group, at any depth), read as the install root. Any fault: False"""
    try:
        if not isinstance(p, str) or p == keys.OPERATOR: return False
        with transaction.tx(keys.OPERATOR) as c:
            return c.execute("SELECT core_operator_member(%s::uuid)", (p,)).fetchone()[0] is True
    except Exception: return False
