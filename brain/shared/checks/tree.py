"""The tree the checks read, and how each says what it found. Every check stands on this file and on nothing else of ours.

known.json is the one list of the breaches we know of and have not mended, by the check that finds them. A breach that stands there is not told again; a new one is,
and so is a line of the list that is true no more. `shared/checks/<name> freeze` takes such lines out. It adds none: only for a check that has no list yet it writes the first."""
import collections
import json
import os
import re
import sys

BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# what is written by hand and is code of the open repository. core/move goes with the move
OURS = ("edge", "shared", "core", "installer")
LEFT_OUT = {"core/move", "results"}
MADE_UP = {"tests", "golden", "examples", "__pycache__", "node_modules"}


KNOWN = "shared/checks/known.json"
FREEZES = sys.argv[-1:] == ["freeze"]
if FREEZES: sys.argv.pop()                                 # so each check reads only the words that are its own
READ = set()                                               # what a check has read: it says how many, so that nobody takes nothing for well


def files(*tops, ends=(".py", ".sql"), tests=False):
    """-> the files under these folders, from the top of the tree, in order. "" among `ends`: programs without an ending too. A folder that is not
    there stops the check: about what it did not see it can say nothing"""
    out = []
    for top in tops or OURS:
        if not os.path.isdir(os.path.join(BRAIN, top)):
            print("%s is not there, so this could not be checked" % top)
            sys.exit(2)
        for root, inside, names in os.walk(os.path.join(BRAIN, top)):
            here = os.path.relpath(root, BRAIN)
            inside[:] = sorted(d for d in inside if not d.startswith((".", "__")) and os.path.join(here, d) not in LEFT_OUT
                               and (tests or d not in MADE_UP))
            out += [os.path.join(here, n) for n in sorted(names) if os.path.splitext(n)[1] in ends and not n.startswith(".")]
    return out


def read(path):
    READ.add(path)
    if not is_there(path):
        print("%s is not there, so this could not be checked" % path)
        sys.exit(2)
    with open(os.path.join(BRAIN, path), encoding="utf-8", errors="replace") as f: return f.read()


def is_there(path): return os.path.exists(os.path.join(BRAIN, path))


def without_comments(sql):
    """SQL as it runs: its comments gone, its lines still where they were"""
    sql = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), sql, flags=re.S)
    return re.sub(r"--[^\n]*", "", sql)


def line_of(text, place): return text.count("\n", 0, place) + 1


def tell(faults, well, whole=True):
    """each fault on a line of its own, and the exit code: 0 all holds, 1 something does not. `read` ends with 2 when what it needs is not there.
    `whole`: the check looked at all it looks at, so what it did not find is gone"""
    check, found, lists = os.path.basename(sys.argv[0]), {}, {}
    if is_there(KNOWN):
        with open(os.path.join(BRAIN, KNOWN), encoding="utf-8") as f: lists = json.load(f)
    for fault in faults: found.setdefault(re.sub(r"^(\S+):\d+ ", r"\1 ", fault), []).append(fault)      # a line moves, and the breach is the same
    known = collections.Counter(lists.get(check, {}))
    new = [line + (" (%d, and %d known)" % (len(of), known[key]) if known[key] or len(set(of)) < len(of) else "")
           for key, of in found.items() if len(of) > known[key] for line in dict.fromkeys(of)]
    gone = ["%s:1 knows of more than there is, «%s»: shared/checks/%s freeze" % (KNOWN, key, check) for key in known if len(found.get(key, [])) < known[key]] if whole else []
    if FREEZES and whole and (not new or check not in lists):
        lists[check] = {key: len(of) for key, of in sorted(found.items())}
        with open(os.path.join(BRAIN, KNOWN), "w", encoding="utf-8") as f: f.write(json.dumps(lists, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        new = gone = []
    left = sum(len(of) for of in found.values()) if not new else 0
    print("\n".join(new + gone) or well + ("; %d known and not mended" % left if left else "") + (" (%d files read)" % len(READ) if READ else ""))
    sys.exit(1 if new or gone else 0)
