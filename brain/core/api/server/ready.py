"""Is this process ready to take requests, and what does it say about itself.

Ready: the listener's own connection stands, the database answers, it is of our form, and at a step this code runs on.
A process that has much to do is not taken out for it. Nor is one whose writes wait for a slow disk: it still reads for everybody.
"""

import re
import threading
from pathlib import Path

from core.api.changes.listener import listen
from core.api.request import outside, remembered, time_limit
from core.api.request.forms import NOBODY
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.server.answer import said

FORM = "groups"                                         # the form of the database this code is written for
LEDGER = Path(__file__).parents[3] / "core/sql/create/upgrades/ledger"
THIS_STEP = max((int(number) for number in re.findall(r"^\s*(\d+)\s", LEDGER.read_text(), re.M)), default=0)     # the newest step this code knows
SILENT_SECONDS = 3.0                                    # the listener hears the database several times a second
FORM_KEPT = remembered.Memory(60)                       # the form changes with a release
FORM_ASKED = remembered.Memory(10)                      # whether it was asked for lately: a probe comes every few seconds, and waits a second for its answer


def ready() -> dict:
    """{ok, error, form, step, oldest_api, this_step}. An upgrade reads the numbers."""
    why, form = _why_not()
    return {"ok": why is None, "error": why, "form": form and form.name, "step": form and form.step, "oldest_api": form and form.oldest_api, "this_step": THIS_STEP}


def _why_not():
    if time_limit.STOPPING: return "it is stopping", None
    heard = listen()
    if not heard["on"]: return "the listener has no connection", None
    if heard["heard"] is None or heard["heard"] > SILENT_SECONDS: FORM_KEPT.forget("form")      # the listener writes too, and may wait for the disk: so ask anew, by reading
    try: form = _form()
    except Refusal: return "the database does not say its form", None
    if form.name != FORM: return "the database is of another form", form
    if form.step < THIS_STEP or form.oldest_api > THIS_STEP:
        return "the database is at step %d and runs with an API of step %d or later; this one is of step %d" % (form.step, form.oldest_api, THIS_STEP), form
    return None, form


def _form():
    """As it was known last, and behind that it is asked anew: with much to do the question waits in the queue like any other, and that is no reason to take this process out."""
    form = FORM_KEPT.get("form")
    if form is None: return _ask_form()
    if not FORM_ASKED.get("form"):
        FORM_ASKED.keep("form", True)
        threading.Thread(target=_ask_form, daemon=True, name="form").start()
    return form


def _ask_form():
    with as_caller(NOBODY) as base: form, = base.execute("SELECT name, step, oldest_api FROM core_form()")
    FORM_KEPT.keep("form", form)
    FORM_ASKED.keep("form", True)
    return form


# ---- the addresses --------------------------------------------------------------------------------------------------------------

def readyz(asked):
    """* 200 or 503, for the machine that decides whether requests come here."""
    now = ready()
    return said(now, 200 if now["ok"] else 503)


def healthz(asked):
    """* The process answers."""
    return {"ok": True}


def health(asked):
    """* For anybody: does it work, and which build is it. Nothing more."""
    return {"ok": ready()["ok"], "version": outside.outside().settings["build"]}
