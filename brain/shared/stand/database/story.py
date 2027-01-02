"""A story in a text, played on a real database. One case a line, `who | what they do | what must come out`; the lines are one story from top to bottom."""

import re
from pathlib import Path

from shared import postgres
from shared.stand.database.real import fresh

REFUSALS = {"42501", "23514", "23505", "22023", "25006", "54000", "55006"}      # with VX…: what the database says no by. Anything else is a fault


def play(story: Path, verbs: dict, begin, up_to=None) -> int:
    """verbs: {a pattern of what they do: function(world, who, *its parts) -> what came out}. begin(database) -> the world the verbs are given.
    -> how many lines came out otherwise; each is printed."""
    world, wrong = begin(fresh(story.stem, up_to)), 0
    for number, (who, does, must) in _lines(story):
        came = _do(world, verbs, who, does)
        if not _as_must(must, came):
            wrong += 1
            print("%s:%d %s %s: must be «%s», and came out «%s»" % (story.name, number, who, does, must, came))
    return wrong


def _lines(story):
    """The first line names the columns. An empty line and one that begins with # say nothing."""
    lines = [(number, line) for number, line in enumerate(story.read_text(encoding="utf-8").splitlines(), 1) if line.strip() and not line.startswith("#")]
    for number, line in lines[1:]:
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 3: raise AssertionError("%s:%d is not «who | what they do | what must come out»" % (story.name, number))
        yield number, parts


def _do(world, verbs, who, does):
    for pattern, verb in verbs.items():
        found = re.fullmatch(pattern, does)
        if found is None: continue
        try: return str(verb(world, who, *found.groups()))
        except postgres.Error as error:
            code = error.sqlstate or ""
            if code not in REFUSALS and not code.startswith("VX"): return "a fault: %s %s" % (code, error)
            return "no: %s %s %s" % (error.says, error.detail or "", error.constraint or "")
    raise AssertionError("no verb knows how one «%s»" % does)


def _as_must(must, came):
    """`no`: refused. `no: <words>`: refused, and these words stand in the reason. Anything else, such as `nothing`, is what a verb gave, word for word."""
    if must == "no": return came == "no" or came.startswith("no: ")
    if must.startswith("no: "): return came.startswith("no: ") and must.removeprefix("no: ").casefold() in came.casefold()
    return came == must
