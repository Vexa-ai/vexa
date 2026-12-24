# trace

What an install asks the brain, request by request, without a change to the installer. Python loads
[`sitecustomize.py`](sitecustomize.py) by itself when this folder is on `PYTHONPATH`; it writes one JSON line for each request and for the
begin of each phase to the file `TRACE_TO`, and adds `TRACE_DELAY_MS` to each request, as a distant server would.
An installer that sends a release as one request has three phases: `read`, `look` (what would change), and `after`, which is the write.
[`../phases.py`](../phases.py) and [`../old_records.py`](../old_records.py) use it.
