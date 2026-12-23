"""signin_callback.py · the callback's state check, the id claims, and admitting the person. Every signin global is read as signin.NAME at call time, because the offline checks reassign them."""
import base64, hmac, json, time
import signin


def state_bad(cfg, st, state, code, q):
    return (not st or st.get("g") != cfg["gen"] or st.get("i") != cfg.get("tag") or not isinstance(st.get("s"), str) or not state or not code or signin.first(q, "error")
            or not hmac.compare_digest(st["s"], state) or not isinstance(st.get("t"), int) or time.time() - st["t"] > signin.STATE_SECONDS)


def state_used(st):
    """True when this state was used already; else marks it used"""
    with signin.LOCK:                                                             # review L9: one state, one use (this process)
        now = time.time()
        for k in [k for k, t in signin.USED.items() if now - t > 900]: del signin.USED[k]
        if st["s"] in signin.USED: return True
        signin.USED[st["s"]] = now
    return False


def id_claims(cfg, code, verifier, nonce):
    """the verified id's claims for this code, or None"""
    tok = signin.exchange(cfg, code, verifier)
    if not tok or not isinstance(tok.get("id_token"), str): return None
    try: c = json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1] + "==="))   # straight from the token door (3.1.3.7)
    except Exception: c = None
    if not isinstance(c, dict) or not isinstance(c.get("nonce"), str) or not hmac.compare_digest(c["nonce"], nonce) \
            or c.get("aud") != cfg["client_id"] or c.get("iss") not in signin.doors(cfg).issuers or not isinstance(c.get("exp"), int) or isinstance(c.get("exp"), bool) \
            or c["exp"] < time.time() - 60 or not isinstance(c.get("sub"), str) or not c["sub"] \
            or (cfg.get("tag") and len(c["sub"]) > 255):
        return None
    return c


def admit_person(cfg, c, addr, mode, attach):
    """-> (person, credential key, the person it was bound to) or None"""
    op = signin.S.seedkeys.OPERATOR
    k = signin.credential_key(c["iss"], c["sub"])
    iss = signin.issuer_of(cfg)                                                 # an added provider's person is its issuer's alone: no record sends it to another
    bound = None if attach or iss else signin.credential_of(k, mode)             # C17: a sign-in added to a person signs in as that person
    person = bound or (signin.person_of(cfg, addr, c["sub"], op) if mode == "a" else signin.open_id(op, c["sub"], iss))
    if not person or person == op: return None                                  # step 72: nobody signs in as the install root
    person = signin.after_erase(person)                                          # an erased account signs up again as a new, empty one
    if not person: return None
    return person, k, bound


def admit_written(cfg, c, person, addr, hd, mode, k, bound, landing=None):
    new = bool(landing) and signin.new_person(person)                           # read before its own nodes are written: only a new person keeps a name
    if mode == "c":
        r = signin.open_nodes(cfg, person, addr, hd)
        if r[0]:
            signin.profile(person, c, bound)                                    # after admission and the person's own nodes; never refuses
            if not signin.issuer_of(cfg): signin.verified_email(person, c)      # the declared provider's word alone: others act on this address
            if new: signin.landing_kept(person, landing)                        # the name its first sign-in started from
        return r + (c["sub"], k if bound else None)
    if not signin.own_nodes(person):                                             # its Person node and its own Group, made by itself, once
        return None, None, None, None, None, None
    signin.account_nodes(person)                                                 # what a new account gets and its Grant; never refuses.
    signin.profile(person, c, bound)                                             # the operator's Person is an account like any other
    signin.verified_email(person, c)                                             # the address the mail broker may trust; never refuses
    if new: signin.landing_kept(person, landing)                                 # the name its first sign-in started from
    return person, addr, hd, mode, None, k if bound else None
