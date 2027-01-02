"""How long does each kind of write take, by how many statements?   Each kind alone, again and again, by one person of a full Brain.

    python -m measured.writes      runs beside the Brain, after made.py. It asks for 100 people and 30 records of each at the least

A kind is (name, prepare, the bound in milliseconds for 95 of 100, how often). `prepare` makes ready what the clock shall not count, and gives a
function of n that writes once and says whether it went as it should."""
import json
import os
import subprocess
import sys
import time

from asked import ask
from keys import keys_of
from measured import arrivals, made
from measured.statements import Statements

BOUND, INSTALL_BOUND = 500, 20000           # milliseconds for 95 of 100: a write of a person, and the install of a Package
PROBE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "probe")
LONG = " ".join(made.WORDS[k * 7 % len(made.WORDS)] + str(k % 1000) for k in range(8000))


def write(key, *ops):
    """One write of these operations -> what each gave, or None when it was refused"""
    status, answer = ask("POST", "/v1/batch", {"ops": list(ops)}, key)
    return answer["results"] if status == 200 else None


def new(name, **more): return {"op": "make", "body": {"kind": "Parcel", "name": name, **more}}
def link(src, kind, dst): return {"op": "link", "src": src, "dst": dst, "kind": kind}


def make(key): return lambda n: write(key, new("made", rank=n))
def fill_a_shelf(key): return lambda n: write(key, link(made.own(0, n), "in", made.shelf(0)))
def note(key): return lambda n: write(key, {"op": "add_fact", "node": made.own(0, 0), "body": {"kind": "said", "text": "made", "n": n}, "source": "made"})


def hundred(key):
    """A long list filed at once: each is made and put on the shelf."""
    return lambda n: write(key, *[op for k in range(50) for op in ({**new("one of many", rank=k), "as": "n%d" % k}, link("$n%d" % k, "in", made.shelf(0)))])


def change_a_word(key):
    [text] = write(key, new("edited", about=LONG))
    return lambda n: write(key, {"op": "edit", "id": text["id"], "rev": n + 1, "change": {"fields": {"name": "edited %d" % n}}})


def share_a_long_text(key):
    texts = [text["id"] for text in write(key, *[new("shared", about=LONG) for _ in range(30)])]
    return lambda n: write(key, link(texts[n], "lies_in", made.group(0)))


def let_one_in(key):
    """One Right in a Group, and all that is in it is seen by one more."""
    return lambda n: write(key, link(made.person(made.GROUP + n), "see", made.group(0)))


def take_it_back(key):
    return lambda n: write(key, {**link(made.person(made.GROUP + n), "see", made.group(0)), "op": "unlink"})


def end(key):
    ids = [text["id"] for text in write(key, *[new("to end") for _ in range(40)])]
    return lambda n: write(key, {"op": "end", "id": ids[n]})


def install(_):
    """A small Package, by the command that a new Brain begins with. The start of that command is in the time."""
    return lambda n: subprocess.run(["/app/shared/deploy/run/first-packages", PROBE], stdout=sys.stderr).returncode == 0


WRITES = [
    ("make a record", make, BOUND, 100),
    ("put a record on a shelf", fill_a_shelf, BOUND, 30),
    ("add a Fact", note, BOUND, 100),
    ("100 operations in one write", hundred, BOUND, 10),
    ("change one field of a long text", change_a_word, BOUND, 30),
    ("share a long text", share_a_long_text, BOUND, 30),
    ("let one more into a Group", let_one_in, BOUND, 30),
    ("take that back", take_it_back, BOUND, 30),
    ("end a record", end, BOUND, 30),
    ("install a Package", install, INSTALL_BOUND, 1),
    ("install it again, nothing changed", install, INSTALL_BOUND, 1),
]


def main():
    [key] = keys_of([made.person(0)])
    statements, times, by_statement = Statements(), {}, {}
    make(key)(0)                                # what a first write loads is not what is measured
    for name, prepare, bound, often in WRITES:
        once = prepare(key)

        def all_of_them():
            answers = []
            for n in range(often):
                begun = time.perf_counter()
                right = bool(once(n))
                answers.append(((time.perf_counter() - begun) * 1000, right))
            return answers
        answers, each, slowest = statements.of(all_of_them, often)
        times[name], by_statement[name] = arrivals.told(answers, bound), {"of_each": each, "slowest": slowest}
    print(json.dumps({"times": times, "statements": by_statement}))


if __name__ == "__main__":
    main()
