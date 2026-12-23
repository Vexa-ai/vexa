"""A signed JSON document read from a source while the service runs: new values without a deploy
(signed-hot.v1). It knows no consumer: what the document means belongs to the caller."""
from vexa_meeting_api.bots.hot.signed.deadline import LeftBehind
from vexa_meeting_api.bots.hot.signed.envelope import MAX_BYTES, MAX_REV, open_signed
from vexa_meeting_api.bots.hot.signed.errors import Refused
from vexa_meeting_api.bots.hot.signed.signed_file import DEADLINE_S, RETRY_S, STALE_S, TTL_S, SignedHotFile
from vexa_meeting_api.bots.hot.signed.trusted_keys import trusted_keys

__all__ = ["DEADLINE_S", "LeftBehind", "MAX_BYTES", "MAX_REV", "RETRY_S", "Refused", "STALE_S", "SignedHotFile",
           "TTL_S", "open_signed", "trusted_keys"]
