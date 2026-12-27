"""python3 -m pkg.schema <verb>

    checks   [packages folder]        the five checks on every package there, a line each (checks.py)
    ceilings [packages folder]        the ceilings file as it may be now, to keep beside the packages (ceilings.py)
    moves    <plan file> look|left|write|check|back --at <folder>   what a Type's records say in old fields, moved to its new shape (moves.py)
"""
import sys

from pkg.send import NoAnswer, Refused, tell
from . import every, packages_folder


def main(args):
    verb, rest = (args or [""])[0], args[1:]
    if verb in ("checks", "ceilings"):
        tell(*every(rest or [packages_folder()], ceilings=verb == "ceilings").split("\n"))
        return 0
    if verb == "moves":
        from .moves import run
        return run(rest)
    print(__doc__, file=sys.stderr)
    return 1


def run_it(args):
    try:
        return main(args)
    except (Refused, NoAnswer) as error:
        tell(error, file=sys.stderr)
    except SystemExit as end:
        if not isinstance(end.code, str):
            raise
        tell(end.code, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(run_it(sys.argv[1:]))
