"""python3 -m pkg.schema <verb>

    checks   [packages folder]        the five checks on every package there, a line each (checks.py)
    ceilings [packages folder]        the ceilings file as it may be now, to keep beside the packages (ceilings.py)
    to-link  <Type>.<field> ...       a field that holds a record's id, key or name -> a link; a dry run unless told to write (to_link.py)
    to-field <Type>.<field> --to ...  a renamed field: its values move to the new name; a dry run unless told to write (to_field.py)
"""
import sys

from pkg.send import NoAnswer, Refused, tell
from . import every, packages_folder


def main(args):
    verb, rest = (args or [""])[0], args[1:]
    if verb in ("checks", "ceilings"):
        tell(*every(rest or [packages_folder()], ceilings=verb == "ceilings").split("\n"))
        return 0
    if verb == "to-link":
        from .to_link import run
        return run(rest)
    if verb == "to-field":
        from .to_field import run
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
