"""What is said about a document that is not used: each kind of failure once per run of failures, each
distinct signed document refused once, and stale and fresh once each."""
from __future__ import annotations

from typing import Callable, Optional

from vexa_meeting_api.bots.hot.signed.errors import Refused
from vexa_meeting_api.machinery.infra.logs import log_event


class RefusalLog:
    """Logs under the consumer's ``event`` name: ``<event>``, ``<event>_stale``, ``<event>_fresh``,
    ``<event>_not_compared``. Never raises, and never quotes a library's own message, which may hold a
    credential or the document: only the kind of failure, and for a refusal its revision and SHA-256."""

    def __init__(self, event: str, span: str, keeping_rev: Callable[[], Optional[int]]) -> None:
        self._event, self._span, self._keeping_rev = event, span, keeping_rev
        self._said: set = set()       # the kinds of failure, and the documents refused, logged in this run

    def failed(self, error: Exception) -> None:
        """A read failed or a document is refused."""
        refused = isinstance(error, Refused)
        kind = error.why if refused else type(error).__name__
        document = error.document if refused else None
        # a second document refused for the same reason is not hidden by the first
        said = (kind, document) if document is not None else kind
        if said in self._said:
            return
        self._said.add(said)
        fields = {"error": f"Refused: {error}"[:300] if refused else kind}
        if document is not None:
            fields.update(rev=document[0], sha256=document[1])
        self._log(self._event, "error", fields)

    def good_read(self) -> None:
        """A run of failures has ended: each kind may be said again."""
        self._said.clear()

    def stale(self, age_s: float) -> None:
        self._log(f"{self._event}_stale", "error", {"age_s": round(age_s)})

    def fresh(self, after_s: float) -> None:
        self._log(f"{self._event}_fresh", "info", {"after_s": round(after_s)})

    def not_compared(self) -> None:
        self._log(f"{self._event}_not_compared", "warning",
                  {"why": "this revision was used before and no sha256 of it was stored"})

    def _log(self, event: str, level: str, fields: dict) -> None:
        try:
            log_event(event, audience="ops", level=level, span=self._span,
                      fields={**fields, "keeping_rev": self._keeping_rev()})
        except Exception:  # noqa: BLE001 — a log that cannot be written is not the caller's failure either
            pass
