"""The verified address of a person with two sign-ins: the newest verified_email fact (what who-attest and who read) names the
address of the latest sign-in that verified one. No database: a fake fact store that answers the query new_account sends.
  python3 core/tests/api/signin/test_verified_email.py"""

import json
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import batch
from core.api.records import keys
from core.api.request import transaction
from core.api.signin import new_account
from core.tests import client

C = client.Checks()
P = "11111111-1111-4111-8111-111111111111"
FACTS = []   # (id, body) of verified_email facts on identity:<person>, in the order written


def write(who, ops, *a, **k):
    for o in ops:
        if o.get("op") == "fact": FACTS.append((len(FACTS) + 1, o["body"]))
    return [{}]


class Tx:
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, args):
        rows = sorted(FACTS, reverse=True)
        if "body->>'k' = %s" in q: rows = [r for r in rows if r[1].get("k") == args[2]]
        s.row = (json.dumps(rows[0][1]),) if rows else None
        return s
    def fetchone(s): return s.row


batch.write, transaction.tx = write, lambda who: Tx()
keys.key_id = lambda a, b: "22222222-2222-4222-8222-222222222222"
A = {"email": "ana@one.example", "email_verified": True, "iss": "https://accounts.google.com", "sub": "a-1"}
B = {"email": "ana@two.example", "email_verified": True, "iss": "https://login.example", "sub": "b-1"}


def newest(): return FACTS[-1][1]["email"] if FACTS else None


new_account.verified_email(P, A)
new_account.verified_email(P, B)
C.add("after sign-ins A then B the newest verified address is B's", newest() == B["email"], FACTS)
new_account.verified_email(P, A)
C.add("signing in with A again makes A's address the newest", newest() == A["email"], FACTS)
n = len(FACTS)
new_account.verified_email(P, A)
C.add("A once more writes nothing new", len(FACTS) == n, FACTS)
C.done("verified_email")
