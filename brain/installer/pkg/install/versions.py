"""Versions and ranges, and the one line of package.py that says them."""
import re

from pkg.read import Refused

LINE = re.compile(rb'(package\s*=\s*Package\(\s*"[^"]+"\s*,\s*")([0-9]+(?:\.[0-9]+)*)(")')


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
    """A package's files, its version line saying this version"""
    line = files["package.py"]
    if not LINE.search(line):
        raise Refused("package.py says no version: package = Package(\"Name\", \"1.0.0\", ...)")
    return dict(files, **{"package.py": LINE.sub(lambda m: m.group(1) + version.encode() + m.group(3), line, count=1)})
