"""A package tried alone: made into a release, installed into a stand-in brain, its pages worked out, its tools run.

    python3 alone.py <package>...            run each package's tests/alone.json; exit 1 if anything differs
    python3 alone.py --page <package>        the same packages and records, on a plain page at http://127.0.0.1:8931/panel

No brain, no key and no network: the brain and every outside service are the stand-ins of doubles/. The packages a package uses
are installed with it. Packages are looked for in brain/packages, or in the folder PKG_PACKAGES names.
"""
import copy
import datetime
import json
import os
import sys

from doubles.brain import NOT_CHECKED
from doubles.brain import NotAnswered, Outside
from doubles.page_reader import read as read_page
from doubles.page_server import serve
from doubles.releases import StandInBrain
from pkg import install, release, send
from pkg.corepath import packages_root
from pkg.read import folders, from_disk

# The plain page that --page serves: ui/ of the small Shell the installer is tested with.
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pkg", "tests", "small", "shell", "ui")
NO_CASE = {"records": {}, "links": [], "outside": {}, "tools": [], "pages": {}, "as": "priya"}      # "as": who acts when no tool names anyone


def compiled(name, root):
    """{path: body} of every JSON part of one package's release"""
    parts = release.compile_package(from_disk(root), name)
    return {path: json.loads(body) for path, body in parts.items() if path.endswith(".json")}


def with_used(name, root):
    """{package: its parts}: the package and every package it uses, on and on, each after the ones it uses. Packages that use
    each other are refused, by their names."""
    done, open_now = {}, []

    def put(one):
        if one in open_now:
            raise SystemExit("packages that use each other: " + " -> ".join(open_now[open_now.index(one):] + [one]))
        if one not in done:
            open_now.append(one)
            parts = compiled(one, root)
            for used in parts["release.json"].get("uses") or {}:
                put(used.lower())
            open_now.pop()
            done[one] = parts

    put(name)
    return done


def installed(names, root):
    """(a stand-in brain with these packages installed by one request, [what stands in the way, or would change a second time])"""
    brain = StandInBrain()
    changes = install.changes_for("install", names, brain, [root])
    looked = send.look(brain, changes)
    if looked.in_the_way:
        return brain, ["%s: %s" % (one["package"], one["why"]) for one in looked.in_the_way]
    send.write(brain, changes, looked.digest)
    again = send.look(brain, install.changes_for("install", names, brain, [root])).changes
    return brain, ["%s: a second install would change %s" % (one["package"], one["key"]) for one in again]


def case_of(name, root):
    path = os.path.join(folders(root)[name], "tests", "alone.json")
    if not os.path.isfile(path):
        return copy.deepcopy(NO_CASE)
    with open(path, encoding="utf-8") as f:
        return dict(NO_CASE, **json.load(f))


def differs_in_pages(parts, case):
    """what each named record's View reads, against what is written"""
    records, wrong = case["records"], []
    types = {body["name"]: body for held in parts.values() for path, body in held.items()
             if path.startswith("types/") and not path.endswith(".seed.json")}
    for name, expected in case["pages"].items():
        ends = [{"kind": code, "dir": "out", "id": dst, "body": records[dst]} for src, code, dst in case["links"] if src == name]
        ends += [{"kind": code, "dir": "in", "id": src, "body": records[src]} for src, code, dst in case["links"] if dst == name]
        (projection,) = types[records[name]["kind"]]["projections"].values()
        got = read_page(projection["shape"], {"id": name, "body": records[name], "facts": [], "ends": ends},
                        datetime.datetime.now(datetime.timezone.utc))
        for field, value in expected.items():
            if got.get(field) != value:
                wrong.append("page of %s: %s reads %s, not %s" % (name, field, json.dumps(got.get(field)), json.dumps(value)))
    return wrong


def differs_in_tools(brain, tools, outside, cases):
    """each tool in turn, as the person named, against the record it should leave"""
    made, wrong = {}, []
    for case in cases:
        name, on = case["tool"], case.get("on")
        tool, given = tools[name], {k: made.get(v, v) if isinstance(v, str) else v for k, v in case["with"].items()}
        for need, value in (("record", on), ("rev", brain.records[on]["rev"] if on else None)):
            if need in tool["input_schema"]["properties"]:       # a move names its record and the revision it was read at
                given.setdefault(need, value)
        try:
            out = brain.run_tool(tool, given, case["as"], opened=on, outside=outside)
        except NotAnswered as error:
            wrong.append("%s: %s" % (name, error))
            continue
        record = next((one["id"] for one in out if one and "id" in one), None)       # a get that found nothing answers None
        if record is None and None in out and ("leaves" in case or "existing" in case):
            wrong.append("%s: found no record" % name)                                # and the run goes on
        if record:
            made["@" + name] = record
            body = json.loads(brain.records[record]["body"])
            wrong += ["%s: leaves %s %s, not %s" % (name, field, json.dumps(body.get(field)), json.dumps(value))
                      for field, value in case.get("leaves", {}).items() if body.get(field) != value]
        if "existing" in case and out[0] is not None and bool(out[0].get("existing")) != case["existing"]:
            wrong.append("%s: the record was %s" % (name, "there already" if out[0].get("existing") else "new"))
        wrong += ["%s: does not ask %s with %s" % (name, call, json.dumps(args))
                  for call, args in case.get("asks", {}).items() if (call, args) not in outside.asked]
    return wrong


def try_package(name, root):
    """[what differs]: runs its tests/alone.json (packages/README.md says what may stand in it). A package without that file is
    only installed, and installed again to see that nothing changes."""
    parts, case = with_used(name, root), case_of(name, root)
    brain, wrong = installed(list(parts), root)
    if wrong:
        return wrong
    person = min({tool["as"] for tool in case["tools"]} or {NO_CASE["as"]})
    brain.put(case["records"], case["links"], person)
    tools = {body["name"]: body for held in parts.values() for body in held.values() if body.get("kind") == "Tool"}
    return differs_in_pages(parts, case) + differs_in_tools(brain, tools, Outside(case["outside"]), case["tools"])


def main(args):
    root = packages_root()
    if not args or args == ["--page"]:
        print(__doc__)
        return 2
    if args[0] == "--page":
        parts = with_used(args[1], root)
        serve(parts, case_of(args[1], root), PAGE)
        return 0
    wrong = ["%s: %s" % (name, line) for name in args for line in try_package(name, root)]
    print("\n".join(wrong) or "all as written")
    print("not checked here: " + ", ".join(NOT_CHECKED))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
