"""The command that moves old values (python3 -m pkg.schema moves), given on a stand-in brain, for the tests beside this file."""
import contextlib
import io
import json
import os
from unittest import mock

from pkg.schema import moves, to_fact, to_field, to_link, to_record
from pkg.schema.__main__ import main


def plan_file(path, type, steps, stays=None):
    """the plan file of these steps, (name, verb, move) each, or with what it waits for as a fourth -> its path"""
    said = [dict(zip(("name", "verb", "move", "waits_for"), step)) for step in steps]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": type, "steps": said, "stays": stays or {}}, f)
    return path


def command(brain, plan, do, at, *more, origin="https://brain.example"):
    """-> (the exit code, what was on the screen)"""
    out = io.StringIO()
    with contextlib.ExitStack() as patches:
        patches.enter_context(mock.patch.dict(os.environ, VEXA_BRAIN=origin))
        patches.enter_context(contextlib.redirect_stdout(out))
        for module in (moves, to_fact, to_field, to_link, to_record):
            patches.enter_context(mock.patch.object(module, "Records", lambda at, **how: brain))
        return main(["moves", plan, do, "--at", at, *more]), out.getvalue()
