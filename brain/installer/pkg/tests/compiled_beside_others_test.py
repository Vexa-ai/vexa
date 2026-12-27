"""A package compiles to the same release in a process of its own and after others in one process, in any order.

Readings of packages, and what is read of the core's own files, are kept between the compiles of one process (release/packages.py). Whoever
compiles several packages in one run rests on it that nothing of one compile reaches the next. The packages are Sample, Feed and those of
full/. In one run they go from first to last, in another from last to first, so each of them once comes after each other one."""
import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys

from where import FULL, SAMPLES
from pkg.read import from_disk
from pkg.release import compile_package

SOURCES = from_disk(FULL, SAMPLES)
AT_ONCE = 4          # processes


def compiled(names):
    """{package: {path: the sha256 of that part}} of these packages, compiled here one after the other"""
    return {name: {path: hashlib.sha256(part).hexdigest() for path, part in compile_package(SOURCES, name).items()} for name in names}


def in_a_process(names):
    """The same, from a new process"""
    done = subprocess.run([sys.executable, os.path.abspath(__file__), *names], capture_output=True, text=True)
    assert done.returncode == 0, "%s: %s" % (" ".join(names), done.stderr[-1500:])
    return json.loads(done.stdout)


def main():
    names = sorted(SOURCES.names())
    orders = [names, names[::-1]]
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        *alone, forth, back = pool.map(in_a_process, [[name] for name in names] + orders)
    alone = {name: parts[name] for name, parts in zip(names, alone)}
    differ = ["%s, compiled %s: %s" % (name, how, ", ".join(sorted(path for path in {*alone[name], *beside[name]} if alone[name].get(path) != beside[name].get(path))))
              for how, beside in (("after those before it by name", forth), ("after those behind it by name", back)) for name in names
              if beside[name] != alone[name]]
    assert not differ, "\n".join(["not what it compiles to by itself:", *differ])
    print("compiled beside others ok: %d packages" % len(names))


if __name__ == "__main__":
    if sys.argv[1:]:
        print(json.dumps(compiled(sys.argv[1:])))
    else:
        main()
