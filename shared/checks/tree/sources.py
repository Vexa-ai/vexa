"""What the checks `reading.py`, `two_places.py`, `left_over.py`, `doors.py` and `names_there.py` share: which files are ours, the text of a file without its comments, and how a fault is told.

Each reads any folder, so one check serves this repository, and a repository beside it:

    python3 shared/checks/tree/<check>.py [--root <folder>] [--since <commit>]

Without --since every fault is told, and one is enough to fail. With it the same is read as it lay at that commit, and only what is more than there was
fails; the rest is counted in the last line. So there is no list of what is allowed, and nobody can write himself into one.
Exit 0 all holds, 1 something does not, 2 it could not be read."""
import argparse
import collections
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tokenize

CODE = (".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".go", ".sql", ".sh")
# made by a program, made up for a trial, or not ours
NOT_OURS = {"node_modules", "dist", "build", "vendor", "native", "__pycache__", ".git"}
LEFT_OUT = {".github", "tests", "test", "golden", "examples", "fixtures", "mock", "doubles", "eval", "probes", "debug",
            "load", "stand", "proofs", "docs", "upgrades", "alembic"}
A_TEST = re.compile(r"(^|[._])(test|spec|d|min|config)\.\w+$|^test_|^conftest|^fakes?\.|^validate\.mjs$|-stand-in\.")


def files(root, ends=CODE, tests=False):
    """-> {the path from `root`: its text} of the code that runs, or with `tests` of those beside it too, and of programs with no ending. What git ignores is not there"""
    said = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, text=True)
    if said.returncode == 0 and said.stdout: names = said.stdout.split("\0")
    else: names = [os.path.relpath(os.path.join(at, f), root) for at, _, its in os.walk(root) for f in its]
    out = {}
    for name in sorted(filter(None, set(names))):
        *folders, last = name.split("/")
        if not (last.endswith(ends) or tests and ends != ("README.md",) and "." not in last) or (A_TEST.search(last) or LEFT_OUT & set(folders)) and not tests or NOT_OURS & set(folders): continue
        path = os.path.join(root, name)
        if os.path.isfile(path) and not os.path.islink(path):
            with open(path, encoding="utf-8", errors="replace") as f: out[name] = f.read()
    return out


def blank(found): return re.sub(r"[^\n]", " ", found[0])


def parted(name, text):
    """-> (the code, the comments), each as long as the text, with the other blanked out, so a line stays where it was. The text at the head of a function
    of Python is a comment here"""
    if name.endswith(".py"):
        lines, comments, before = text.splitlines(True), [], None
        said = [re.sub(r"[^\n]", " ", line) for line in lines]
        try:
            for t in tokenize.generate_tokens(io.StringIO(text).readline):
                if t.type == tokenize.COMMENT or t.type == tokenize.STRING and before in (None, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.NL): comments.append(t)
                if t.type not in (tokenize.COMMENT, tokenize.NL): before = t.type
        except (tokenize.TokenError, SyntaxError): return text, ""
        for t in comments:
            for n in range(t.start[0], t.end[0] + 1):
                line = lines[n - 1]
                a, b = t.start[1] if n == t.start[0] else 0, t.end[1] if n == t.end[0] else len(line.rstrip("\n"))
                said[n - 1] = said[n - 1][:a] + line[a:b] + said[n - 1][b:]
                lines[n - 1] = line[:a] + " " * (b - a) + line[b:]
        return "".join(lines), "".join(said)
    form = {".sql": r"/\*.*?\*/|--[^\n]*|'(?:[^']|'')*'", ".sh": r"(?:(?<=\s)|^)#[^\n]*|'[^']*'|\"(?:[^\"\\]|\\.)*\""}.get(
        os.path.splitext(name)[1], r"/\*.*?\*/|//[^\n]*|'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`")
    comment = re.compile(r"/\*|--|//|#")
    code = re.sub(form, lambda m: blank(m) if comment.match(m[0]) else m[0], text, flags=re.S | re.M)
    return code, "".join(c if c == "\n" or c != k else " " for c, k in zip(text, code))


def line_of(text, place): return text.count("\n", 0, place) + 1


def at(root, commit, work):
    """the folder as it lay at that commit, in a folder that is thrown away"""
    git = lambda *words: subprocess.run(["git", "-C", root, *words], capture_output=True, timeout=120)
    came = git("archive", "--format=tar", commit)
    if came.returncode:
        print("the commit %s could not be read: %s" % (commit, came.stderr.decode().strip()[-300:]))
        sys.exit(2)
    with tarfile.open(fileobj=io.BytesIO(came.stdout)) as tar: tar.extractall(work, filter="data")
    return work


def tell(faults, well):
    """faults(root) gives (the file and its line, what is wrong, what it is about). The last says whether it is the same fault after its file moved"""
    asked = argparse.ArgumentParser()
    asked.add_argument("--root", default=".")
    asked.add_argument("--since")
    asked = asked.parse_args()
    found = list(faults(asked.root))
    before = collections.Counter()
    if asked.since:
        with tempfile.TemporaryDirectory() as work: before.update(key for _, _, key in faults(at(asked.root, asked.since, work)))
    now = collections.Counter(key for _, _, key in found)
    new = [(where, wrong) for where, wrong, key in found if now[key] > before[key]]
    lines = dict.fromkeys("%s %s" % of for of in new)
    for line in lines: print(line)
    old = len(found) - len(new)
    print("%s%s" % ("%d in all" % len(lines) if new else well, "; %d were there before and are not mended" % old if old else ""))
    sys.exit(bool(new))
