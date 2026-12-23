# logs

One log line per event, and one trace id through every service, so a request can be followed from the
Gateway to the Runtime with one search.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `events.py` | the writer of a line, and the list a test collects lines in |
| `trace.py` | the trace id, the user and the worker session of the current request, and the middleware that binds them |

The shape of a line is the contract `logevent.v1`.

**How a service uses it:** a short `logs.py` of its own makes `log_event` with the service's name, and the
middleware in one of three ways: `make_trace_middleware()` writes no line, `make_trace_middleware(log_event)`
one when a request arrives and one when it is answered, and `edge=True` only the arrival. Nothing else in the
service writes to stdout.

A value in `fields` that JSON has no form for, such as a date or an id object, is written as its text: a line
never fails the request it describes.

**What it does not do:** it hides no credential in the lines other libraries print. The Gateway, which
receives keys in addresses, does that in its own `logs/`.
