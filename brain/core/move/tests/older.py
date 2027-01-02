"""Where is the Brain of version 1.6?   Its files come out of git, or from OLDER_TREE. A help for the tests of the move, not a test."""
import contextlib
import json
import os
import subprocess
import sys
import tempfile

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
OLDER = "322431bec2"                                    # the last of version 1.6, the one that runs
SECONDS = 120
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "shared", "load")]


@contextlib.contextmanager
def older_tree():
    """The folder `brain` as it was. When neither has it, the test fails: a test that was left out counts for nothing."""
    if os.environ.get("OLDER_TREE"):
        yield os.environ["OLDER_TREE"]
        return
    top, inside = git("rev-parse", "--show-toplevel", "--show-prefix").decode().split("\n")[:2]
    with tempfile.TemporaryDirectory(prefix="brain-older-") as folder:
        subprocess.run(["tar", "-x", "-C", folder], input=git("archive", "%s:%s" % (OLDER, inside.rstrip("/")), at=top), timeout=SECONDS, check=True)
        yield folder


def git(*asked, at=BRAIN): return subprocess.run(["git", "-C", at, *asked], stdout=subprocess.PIPE, timeout=SECONDS, check=True).stdout


def examples_of_the_language(tree):
    """[(the name of the file, the whole text)]: what the older language took."""
    folder = os.path.join(tree, "shared", "contracts", "language.v2", "examples")
    for name in sorted(os.listdir(folder)):
        if name.startswith("accept-"):
            with open(os.path.join(folder, name)) as f:
                said = json.load(f)
            if isinstance(said["value"], dict) and said["value"].get("kind") in ("Automation", "Tool", "Mapping"):      # some are one Step alone
                yield name, said["value"]
