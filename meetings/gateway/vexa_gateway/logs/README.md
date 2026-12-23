# logs

This service's log lines: the shared log (`vexa_shared.logs`) under the name `gateway`, and the filter
that keeps keys out of the web server's own lines.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `scrub.py` | keys never reach a log line: a credential in a logged URL is replaced by [redacted] |
