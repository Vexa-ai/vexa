"""From two trees to the list of their differences. Runs on the machine itself; what asks runs beside each Brain."""
import collections
import concurrent.futures
import contextlib
import fnmatch
import json
import os
import shutil
import sys
import tempfile

import brain
from answers import older, same

PARTS = {"database": "core/sql", "api": "core/api", "installer": "installer"}
TASKS = 400             # records made in each of the two before they are asked
MEANT_BY_THE_MOVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "meant.json")       # a line comes in when it was seen and wanted


def compare(old, new, only=None, meant=None):
    """-> how the command ends"""
    was_before = older.is_older(old)
    if was_before and only:
        print("same-answer: a Brain of version 1.6 shares no part with one of today: --only does not go with it", file=sys.stderr)
        return 2
    try:
        if was_before:
            with brain.Server() as server:
                before, after = older.moved(server, old, new, TASKS)
        else:
            with mixed(old, new, only) as second, concurrent.futures.ThreadPoolExecutor(2) as pool:
                before, after = pool.map(whole, (old, second))
    except (brain.CouldNotStart, OSError) as why:
        print("it could not start: %s" % why, file=sys.stderr)
        return 2
    return report(before, after, known(meant or (MEANT_BY_THE_MOVE if was_before else None)))


@contextlib.contextmanager
def mixed(old, new, only):
    """The new tree; with `only`, the old one with that part of the new in its place."""
    if not only:
        yield new
        return
    with tempfile.TemporaryDirectory(prefix="brain-mixed-") as folder:
        tree, part = os.path.join(folder, "brain"), PARTS[only]
        shutil.copytree(old, tree, symlinks=True)
        shutil.rmtree(os.path.join(tree, part))
        shutil.copytree(os.path.join(new, part), os.path.join(tree, part), symlinks=True)
        yield tree


def whole(tree):
    """A Brain of this tree, filled and asked everything -> {question: [status, answer]}"""
    with brain.Server() as server:
        return brain.Brain(server, tree).run("answers.ask", "whole", given={"tasks": TASKS})


def known(path):
    if not path:
        return {}
    with open(path) as f:
        return json.load(f)


def report(before, after, meant):
    found, expected = [], 0
    for sort, question, what in same.differences(before, after):
        if any(fnmatch.fnmatchcase(question, begins + "*") for begins in meant):
            expected += 1
        else:
            found.append((sort, question, what))
    for sort, question, what in sorted(found):
        print("%-7s %s\n        %s" % (sort.upper(), question, what))
    print("%d answers compared, %d of them refusals" % (len(before), sum(status >= 400 for status, _ in before.values())))
    count = collections.Counter(sort for sort, _, _ in found)
    print("differences: %s; meant: %d" % (", ".join("%d %s" % (n, sort) for sort, n in sorted(count.items())) or "none", expected))
    return 1 if found else 0
