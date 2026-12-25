"""Versions and ranges, and the one line of package.py that says them."""
import ast
import re

from pkg.read import Refused
from pkg.read.line import is_package_line


def numbers(version):
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version or ""):
        raise Refused("version %r: a version is numbers joined by dots" % version)
    return tuple(int(part) for part in version.split("."))


def above(one, other):
    return numbers(one) > numbers(other)


def next_patch(version):
    """1.4.2 -> 1.4.3"""
    *front, last = version.split(".")
    return ".".join([*front, str(int(last) + 1)])


def satisfies(version, wanted):
    """Whether a version is inside a range: "^1.60.0" is 1.60.0 up to, not including, 2.0.0 ("^0.30.6": up to 0.31.0, "^0.0.3": 0.0.3
    only); a bare "1.2.3" is that version only"""
    if not re.fullmatch(r"\^?[0-9]+(\.[0-9]+)*", wanted or ""):
        raise Refused("range %r: a range is ^<version> or <version>" % wanted)
    have, low = numbers(version), numbers(wanted.lstrip("^"))
    width = max(len(have), len(low))
    have, low = have + (0,) * (width - len(have)), low + (0,) * (width - len(low))
    if not wanted.startswith("^"):
        return have == low
    lead = next((at for at, part in enumerate(low) if part), width - 1)
    return have >= low and have[:lead + 1] == low[:lead + 1]


def with_version(files, version):
    """A package's files, its version line saying this version: the second argument of the `package = Package(...)` statement, and
    nothing else, a docstring that shows such a line included"""
    source = files["package.py"]
    at = version_at(source)
    if at is None:
        raise Refused("package.py says no version: package = Package(\"Name\", \"1.0.0\", ...)")
    row, start, end = at
    lines = source.splitlines(keepends=True)
    literal = lines[row][start:end]
    quote = literal[-1:]
    lines[row] = lines[row][:start] + literal[:literal.index(quote) + 1] + version.encode() + quote + lines[row][end:]
    return dict(files, **{"package.py": b"".join(lines)})


def version_at(source):
    """(line index, first byte, end byte) of the version's text in the package statement, or None when it has none on one line"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):                 # ValueError: a NUL byte, on the Pythons that do not call it a syntax error
        return None
    for statement in tree.body:
        if is_package_line(statement) and isinstance(statement.value, ast.Call) and len(statement.value.args) == 2:
            value = statement.value.args[1]
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.lineno == value.end_lineno:
                return value.lineno - 1, value.col_offset, value.end_col_offset
    return None
