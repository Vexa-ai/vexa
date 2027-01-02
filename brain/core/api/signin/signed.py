"""An act signed with one's own key.

The public half lies on the machine, where whoever runs the Brain put it. The signature takes the place of a login: whoever brings the
act may be anybody who is signed in, and whoever signed it is the one who acts.
"""

import hashlib
import json

from core.api.keys import sign
from core.api.keys.as_text import bytes_of
from core.api.nodes import write
from core.api.request import outside
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.signin import admit
from core.api.signin.host import Host
from core.api.signin.login import LONGEST


def do_signed(host: Host, caller: Caller, content: str, signer: str, signature: str, request: str | None = None, try_only: bool = False) -> dict:
    """Does the writes in their name, once. That they signed it stands in the same write: `core_note_signed` refuses the same content again."""
    act = check_signature(content, signer, signature)
    if act["act"] != "write": raise Refusal(400, "invalid", "An erase is asked for at its own door.")
    if not admit.account_still_admitted(host, signer): raise Refusal(403, "not_let_in", "Whoever signed this is not let in here any more.")
    noted = []

    def note(base, results):
        said = {"hash": act["hash"], "act": "write", "ops": len(act["ops"]), "relayed_by": caller.account}
        try: noted.append(base.execute("SELECT core_note_signed(%s, %s)", (said, signer))[0][0])
        except Refusal as no: raise Refusal(409, "already_done", "This was done already.") if no.why == "taken" else no

    done = write.write(Caller(signer, "browser"), act["ops"], request=request, try_only=try_only, sent=act["hash"], last=note)
    # Without a Fact: it was only tried, or this very request was done before and its answer came back.
    return {"account": signer, "hash": act["hash"], **done, **({"fact": noted[-1]} if noted and not done.get("tried") else {})}


def check_signature(content: str, signer: str, signature: str) -> dict:
    """Is it their signature, and is it still in time. That it was not used before the database says, in the write that does it."""
    key = outside.outside().settings["own_keys"].get(signer)
    try: real = key is not None and sign.check_bytes(content.encode(), bytes_of(signature), key)
    except ValueError: real = False
    if not real: raise Refusal(403, "not_signed", "This is not signed by this person.")

    try: said = json.loads(content)
    except ValueError: said = None
    right = (isinstance(said, dict) and said.get("v") == 1 and said.get("act") in ("write", "erase") and isinstance(said.get("until"), int)
             and isinstance(said.get("nonce"), str) and said["nonce"] and isinstance(said.get("ops", []), list)
             and bool(said.get("ops")) == (said["act"] == "write"))
    if not right: raise Refusal(400, "invalid", "What is signed has v: 1, act: write or erase, until, a nonce, and for a write its ops.")
    now = outside.outside().clock()
    if said["until"] <= now: raise Refusal(403, "not_signed", "The time of this signature is over.")
    if said["until"] > now + LONGEST: raise Refusal(400, "invalid", "A signature holds 90 days at the most.")
    return {"act": said["act"], "ops": said.get("ops", []), "hash": hashlib.sha256(content.encode()).hexdigest(), "until": said["until"]}
