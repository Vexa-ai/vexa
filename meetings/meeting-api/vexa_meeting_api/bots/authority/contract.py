"""The words of service-authority.v1 that both sides agree on: its version, the actions, and the
closed sets a request or decision may name. Each set is written once, here."""
from __future__ import annotations

from datetime import timedelta
from typing import Literal, get_args

AUTHORITY_VERSION = "service-authority.v1"

Action = Literal["admit", "continue", "probe"]
ServiceMode = Literal["bot"]
TranscriptionProvider = Literal["vexa", "customer", "none"]
StopScope = Literal["billable_service"]
# How the deciding service will bill what it admits, fixed at admission. meeting-api never interprets
# it: it freezes the value on the meeting and carries it on the terminal system webhook, so a ledger
# rates a meeting by its admission and not by the plan the account is on when the meeting ends.
BillingTreatment = Literal["metered", "included", "commitment"]

ACTIONS = get_args(Action)
TRANSCRIPTION_PROVIDERS = get_args(TranscriptionProvider)
BILLING_TREATMENTS = get_args(BillingTreatment)

FAILURE_POLICY = "closed"               # the only one: an authority that cannot answer admits nobody
MODES = ("enforce", "observe")          # observe records decisions and stops nothing
# a bot already in its meeting while the authority cannot be reached: stopped, or kept and asked about later
CONTINUATIONS_ON_UNAVAILABLE = ("stop", "continue")
DEFAULT_CONTINUATION_ON_UNAVAILABLE = "continue"
BOUNDARY = timedelta(minutes=1)         # how often a running session is asked again
