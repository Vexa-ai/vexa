"""Keys never reach a log line: a credential in a logged URL is replaced by [redacted].

``/ws`` still takes a key in the URL and the live-view relay refuses one; either way the web server's own
lines print the full path with its query. The filter rewrites those records before any handler formats
them, in the message and in every string argument.
"""
from __future__ import annotations

import logging
import re

#: The query parameters whose value is a credential.
CREDENTIAL_PARAMS = ("api_key", "apikey", "access_token", "token", "key")
_PATTERN = re.compile(r"(?i)([?&](?:%s)=)[^&\s\"']*" % "|".join(CREDENTIAL_PARAMS))
REDACTED = "[redacted]"
#: The loggers that print a request's path with its query.
LOGGERS = ("uvicorn.access", "uvicorn.error", "uvicorn")


def scrub(text: str) -> str:
    """``text`` with every credential query value replaced by ``[redacted]``."""
    return _PATTERN.sub(lambda m: m.group(1) + REDACTED, text)


class QueryCredentialFilter(logging.Filter):
    """Rewrites a record's message and string arguments; never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Replace a credential in the record's message and arguments; the record is always kept."""
        if isinstance(record.msg, str):
            record.msg = scrub(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(scrub(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: (scrub(v) if isinstance(v, str) else v) for k, v in record.args.items()}
        return True


def install() -> None:
    """Put the filter on every uvicorn logger that prints a path, once."""
    for name in LOGGERS:
        lg = logging.getLogger(name)
        if not any(isinstance(f, QueryCredentialFilter) for f in lg.filters):
            lg.addFilter(QueryCredentialFilter())
