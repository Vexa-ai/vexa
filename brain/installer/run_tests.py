"""python3 installer/run_tests.py [<part of a name>...]: the tests of the installer and of the open packages, each file on its own.

A file that ends with another code than 0 is named with its last lines, and the whole ends with 1. The test on a real brain is left
out unless it is named: it starts a database (packages/tests/test_on_a_real_brain.py). What a file skipped is said.
"""
import concurrent.futures
import glob
import os
import re
import subprocess
import sys

BRAIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACES = ("installer/**/tests/*_test.py", "installer/**/tests/test_*.py", "packages/**/test_*.py", "packages/**/*_test.py",
          "shared/deploy/compose/tests/*_test.py")
REAL = "test_on_a_real_brain.py"
AT_ONCE, LONGEST = 6, 900          # files at a time; seconds for one


def files(names):
    found = sorted({path for place in PLACES for path in glob.glob(place, root_dir=BRAIN, recursive=True)})
    return [path for path in found if any(name in path for name in names)] if names else [path for path in found if not path.endswith(REAL)]


def run(path):
    """(the last lines of a file that failed, or None; what it says it skipped)"""
    try:
        done = subprocess.run([sys.executable, path], cwd=BRAIN, capture_output=True, text=True, timeout=LONGEST,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except subprocess.TimeoutExpired:
        return "not done after %d s" % LONGEST, []
    said = done.stdout + done.stderr
    skipped = [line.strip() for line in said.splitlines() if re.search(r"\bskip", line, re.I)]
    return (None if done.returncode == 0 else said[-1500:] or "ended with %d" % done.returncode), skipped


def main(names):
    paths = files(names)
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        done = list(zip(paths, pool.map(run, paths)))
    failed = [(path, why) for path, (why, _) in done if why]
    for path, (_, skipped) in done:
        for line in skipped:
            print("skipped in %s: %s" % (path, line[:200]))
    for path, why in failed:
        print("FAIL %s\n%s\n" % (path, why))
    print("installer: %d of %d files pass" % (len(paths) - len(failed), len(paths)))
    return 1 if failed or not paths else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
