"""One harness turn: run it, pass its events on, and give its `done` event last.

Taken from this repository's agent harness, core/agent/llm/ports.py (`run_harness_turn` and `close_event_stream`,
revision 6b26f7b92). Copyright 2025-2026 Vexa.ai Inc. and the Vexa contributors, Apache License 2.0 (LICENSE at the
top of this repository). Changed: only the path of a turn that writes nothing is kept, so there are no mounts, no
git and no commit.
"""


def close_event_stream(events):
    """Close a harness event stream that is no longer read.

    A generator that wraps another with a plain `for` does not close the inner one on every interpreter, so it is
    closed here explicitly. A plain iterable with no `close`, or a generator that has ended, is left as it is.
    """
    close = getattr(events, "close", None)
    if close is None:
        return
    close()


def run_harness_turn(work, prompt, harness, *, allowed_tools=(), session=None, model=None, mcp_config=None):
    """Stream the harness's events; `done` is held back until the stream is closed."""
    done = None
    stream = harness.run_turn(work, prompt, allowed_tools=allowed_tools, session=session,
                              model=model, mcp_config=mcp_config)
    try:
        for ev in stream:
            if ev.get("type") == "done":
                done = ev
                continue
            yield ev
    finally:
        close_event_stream(stream)
    if done is not None:
        yield done
