"""Sealed values (signin/sealed_values.py): the new form tells its holder nothing; a session or a connector's token sealed in the old
signed form opens until OLD_UNTIL, checked as before, and a refresh of it gives the new form. From OLD_UNTIL this test fails: the
old form goes then, with this file. Offline: no database, no brain-api.
  python3 core/tests/api/signin/test_sealed_values.py"""

import base64
import hashlib
import hmac
import json
import os
import sys
import time

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.oauth import auth
from core.api.oauth import tokens as auth_tokens
from core.api.signin import config
from core.api.signin import sealed_values

FAILED = []


def check(what, ok, got=None):
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else "  (%r)" % (got,)))
    if not ok: FAILED.append(what)


def old_seal(k, d):
    """the form every value had before the encryption: base64 JSON and its HMAC-SHA256"""
    raw = base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=").decode()
    return raw + "." + base64.urlsafe_b64encode(hmac.new(k, raw.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()


check("the old form still has its days (it goes on 2027-01-11 with this test)", time.time() < sealed_values.OLD_UNTIL)

keys = config.keys_and_cookies(b"k" * 32, 1, True)
cfg = {"k": keys["k_mcp"], "g": 1, "resource": "https://brain.example.test/mcp"}
now = int(time.time())
person = {"g": 1, "p": "00000000-0000-0000-0000-0000000000a1", "m": "a", "s": "sid1", "e": "ana@example.test", "x": now + 600}
token = {"t": "rt", "g": 1, "p": person["p"], "e": "ana@example.test", "c": "client", "a": now, "gi": "g1", "x": now + 600, "s": "n"}

new = sealed_values.seal(keys["k_session"], person)
check("the new form shows nothing of what it holds", "ana" not in new and "example" not in new and "YW5h" not in new, new)
check("the new form opens with its key", sealed_values.unseal(keys["k_session"], new) == person)
check("the new form does not open with another key", sealed_values.unseal(keys["k_state"], new) is None)

old_cookie = old_seal(keys["k_session"], person)
check("an old session cookie opens today", sealed_values.unseal(keys["k_session"], old_cookie) == person)
check("an old session cookie with a wrong key does not", sealed_values.unseal(keys["k_state"], old_cookie) is None)
check("an old session cookie changed does not", sealed_values.unseal(keys["k_session"], old_cookie[:-2] + "AA") is None)
check("an old value without a session's id and person under the session key does not", sealed_values.unseal(keys["k_session"], old_seal(keys["k_session"], {"g": 1, "x": now + 600})) is None)
check("an old value of no session kind under the session key does not", sealed_values.unseal(keys["k_session"], old_seal(keys["k_session"], dict(person, m="x"))) is None)

old_rt = old_seal(keys["k_mcp"], token)
check("an old refresh token opens today", auth_tokens.unseal(cfg, "rt", old_rt) == token)
check("an old token of another kind is not taken for a refresh token", auth_tokens.unseal(cfg, "at", old_rt) is None)
check("an old code does not open (codes live minutes)", sealed_values.unseal(keys["k_mcp"], old_seal(keys["k_mcp"], dict(token, t="code"))) is None)
check("an old sign-in state does not open", sealed_values.unseal(keys["k_state"], old_seal(keys["k_state"], {"g": 1, "x": now + 60})) is None)
check("an old token past its own end does not", auth_tokens.unseal(cfg, "rt", old_seal(keys["k_mcp"], dict(token, x=now - 1))) is None)

fresh = auth.tokens(cfg, token["p"], token["e"], None, "client", token["a"], token["gi"])["refresh_token"]
check("its refresh gives the new form", fresh.startswith("vxr.") and "ana" not in fresh
      and sealed_values.opened_old(keys["k_mcp"], *fresh[4:].split(".")) is None
      and (auth_tokens.unseal(cfg, "rt", fresh[4:]) or {}).get("p") == token["p"], fresh)

until = sealed_values.OLD_UNTIL
sealed_values.OLD_UNTIL = now - 1
check("after the date an old session cookie does not open", sealed_values.unseal(keys["k_session"], old_cookie) is None)
check("after the date an old refresh token does not open", auth_tokens.unseal(cfg, "rt", old_rt) is None)
check("after the date the new form still opens", sealed_values.unseal(keys["k_session"], new) == person)
sealed_values.OLD_UNTIL = until

print("%d failed" % len(FAILED))
sys.exit(1 if FAILED else 0)
