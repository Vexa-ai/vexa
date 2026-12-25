"""What the checks found, beside the ceilings a packages folder keeps: one line an install prints.

The ceilings are a file beside the packages, `schema-ceilings.json`: {package: {check: [where, ...]}}. The number of places is the
ceiling, and the places say which finding is new when a package goes above it. They are the packages' own, so the installer holds no
package's name. A folder without the file has no ceilings: the numbers are said, and nothing is above. A package the file does not
name starts at none.

    python3 -m pkg.schema checks [packages folder]       what every package has
    python3 -m pkg.schema ceilings [packages folder]     the file as it may be now: a ceiling only falls, and a package not named yet
                                                         gets today's places
"""
import json
import os
import time

from .checks import CHECKS, findings

FILE = "schema-ceilings.json"
SHOWN = 12                                              # places named in the line


def ceilings_of(roots):
    """the ceilings of these packages folders; None when none keeps the file; a text, why not, when the file cannot be read"""
    out = None
    for root in roots:
        path = os.path.join(root, FILE)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    out = dict(out or {}, **json.load(f))
            except Exception as error:                  # not text, not JSON, no object, nested too deep: a signal stops nothing
                return "%s cannot be read: %s" % (FILE, error)
    return out


def signal(files_of, name, bodies, ceilings=None):
    """what is said of one package: {"found": {check: n}, "above": {check: [where new]}, "ms"}. Whatever goes wrong in a check is
    said there and stops nothing"""
    began = time.perf_counter()
    try:
        found = findings(files_of, name, bodies)
        out = {"found": {check: len(places) for check, places in found.items()}}
        if isinstance(ceilings, str):
            out["ceilings"] = ceilings
        elif ceilings is not None:
            held = ceilings.get(name) or {}
            above = {check: [p for p in places if p not in held.get(check, ())]
                     for check, places in found.items() if len(places) > len(held.get(check, ()))}
            out["above"] = above
    except Exception as error:                          # a signal: an install never fails for it
        out = {"error": "%s: %s" % (type(error).__name__, error)}
    out["ms"] = round((time.perf_counter() - began) * 1000, 1)
    return out


def said(name, answer):
    """what signal() answered, as one line for a person"""
    if "error" in answer:
        return "schema %s: not checked (%s)" % (name, answer["error"])
    line = "schema %s: " % name + " · ".join("%s %d" % (check, answer["found"][check]) for check in CHECKS)
    if "ceilings" in answer:
        return line + " · " + answer["ceilings"]
    if "above" not in answer:
        return line + " · no ceilings beside the packages"
    if not answer["above"]:
        return line + " · within the ceilings"
    places = ["%s %s" % (check, place) for check, found in answer["above"].items() for place in found]
    more = " and %d more" % (len(places) - SHOWN) if len(places) > SHOWN else ""
    return line + " · above the ceiling: " + ", ".join(places[:SHOWN]) + more


def bodies_of(parts):
    """the Types and Tools of a compiled package"""
    return [json.loads(content) for path, content in parts.items()
            if path.startswith(("types/", "tools/")) and path.endswith(".json") and not path.endswith(".seed.json")]


def lowered(found, ceilings):
    """the ceilings as they may be now: what is still found of what was allowed; for a package not named yet, what is found"""
    return {name: {check: [p for p in places if name not in ceilings or p in ceilings[name].get(check, ())]
                   for check, places in checks.items()} for name, checks in sorted(found.items())}


def every(roots, ceilings=False):
    """the lines of `checks`, or the text of `ceilings`, for every package in these folders"""
    from . import compiled
    held = ceilings_of(roots)
    if ceilings and isinstance(held, str):
        raise SystemExit(held)                           # never made anew over a file that is there: a ceiling would rise
    if ceilings:
        found = {name: findings(files_of, name, bodies_of(parts)) for name, files_of, parts in compiled(roots)}
        return json.dumps(lowered(found, held or {}), indent=1, sort_keys=True)
    return "\n".join(said(name, signal(files_of, name, bodies_of(parts), held)) for name, files_of, parts in compiled(roots))
