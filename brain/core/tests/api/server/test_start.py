"""The API's start file hands every folder what it asks of the folders above it."""

import glob
import importlib
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import core.api.server.app   # noqa: E402,F401  alone: no stand-in fills a slot here

empty = []
slots = 0
for path in sorted(glob.glob(os.path.join(BRAIN, "core", "api", "*", "above.py"))):
    folder = os.path.basename(os.path.dirname(path))
    above = importlib.import_module("core.api.%s.above" % folder)
    for name in above.__annotations__:
        slots += 1
        if getattr(above, name) is None: empty.append("%s/above.py: %s" % (folder, name))
print("start: %d slots, %d empty %s" % (slots, len(empty), " ".join(empty)))
sys.exit(1 if empty or not slots else 0)
