"""The answer in words, and one line in the install log.

What is wrong is the brain's own sentence. What is added here is the command that helps, which only the installer knows.
"""
import json
import os
import time
from collections import Counter

from .request import brief, tell
from .warn import end_of, ends, said_later

NEXT = {
    "needs": "install the package that declares {name} in the same command",
    "misfits": "mend these records first, or install a release whose kind takes them",
    "older": "to return to an earlier release: python3 -m pkg back {package}@<version>",
    "changed_since": "look again: python3 -m pkg try install <package>",
    "not_only_these": "see all it would do: python3 -m pkg try install <package>",
}
SIGN = {"new": "+", "changed": "~", "gone": "-"}


def say(answer, changes=(), names=None):
    """What the installer noticed itself, beside each change. Then the brain's answer: what is new, changed and gone; what follows from
    that later; whose access moves, always, by name (`names`: names_in); which records do not fit, and what becomes of them; what stands
    in the way, each with its next step."""
    names = names or {}
    lines = [note for change in changes for note in change.notes]
    lines += ["%s %s: %s" % (SIGN[one["change"]], one["package"], names.get(one["key"], one["key"])) for one in answer.changes]
    lines += said_later(changes, {(one["package"], one["key"]): one["change"] for one in answer.changes if one["change"] != "gone"})
    lines += ends(changes, answer)
    lines += [whose_access(one, names) for one in answer.access]
    lines += ["%s: %d of %d records do not fit%s" % (one["kind"], one["misfits"], one["records"], ": " + brief(one["why"]) if one["why"] else "")
              for one in answer.fit if one["misfits"]]
    lines += ["%s: %s %s, %s" % (package, "1 record is now" if count == 1 else "%d records are now" % count, stage, why)
              for (package, stage, why), count in sorted(Counter(map(moved, answer.marked)).items())]
    for one in answer.in_the_way:
        lines.append("in the way of %s: %s" % (one["package"], one["why"]))
        if one["what"] in NEXT and not (one["what"] == "needs" and is_asked_for(one["name"], changes)):
            lines.append("  " + NEXT[one["what"]].format(**one))
    lines += ["%s does not run at a group: %s" % (brief(str(one["key"])), brief(one["why"])) for one in answer.do_not_run]
    lines += ["%s ends; %d packages in groups below still use it" % (one["package"], one["packages"]) for one in answer.used_below]
    if answer.late:
        lines.append("written; the brain's own answer was lost, so what it changed, and whose access moved, is not shown here")
    tell(*lines or ["nothing to change"])


def say_before(changes):
    """For a write that nobody looks at first: what would follow from each record, as far as it is new or changed"""
    lines = [note for change in changes for note in change.notes]
    lines += said_later(changes, {(change.package, record["key"]): "new" for change in changes for record in change.records})
    lines += [end_of(change) for change in changes if not change.records]
    if lines:
        tell("as far as it is new or changed on this brain:", *lines)


def whose_access(one, names):
    who, record = (names.get(one[end], "a record (%s)" % one[end]) for end in ("who", "record"))
    if one["may"] == "member":
        return "%s %s %s, with every right that group holds" % (who, "joins" if one["moves"] == "gains" else "leaves", record)
    return "%s %s the right to %s %s" % (who, one["moves"], one["may"], record)


def is_asked_for(name, changes):
    """Whether what is needed is in this very request, or is what it ends: then the brain's sentence says what is wrong, their order or a
    version, and installing it is no help"""
    key = name[len("@seed:"):] if name.startswith("@seed:") else name
    return any(change.package == name or any(record["key"] == key for record in change.records) for change in changes)


def moved(one):
    """What is said of a record that did not fit and moves on: whose release moves it, to which stage, and why"""
    return one["package"], one["stage"], brief("; ".join(map(str, one.get("why") or ()))) or "it does not fit"


def refusal(refused) -> list[str]:
    """The brain's sentence, and the next step where there is one that needs no name"""
    if refused.places:
        return [refused.why, "  name one with --at: " + ", ".join(brief(str(place)) for place in refused.places)]
    step = NEXT.get(refused.reason, "")
    return [refused.why, "  " + step] if step and "{" not in step else [refused.why]


LOGGED = 1000              # lines the install log keeps: the latest


def log(home, changes, answer, ended, took, group=None):
    """One line for each request, in <home>/installs.jsonl, the latest LOGGED of them: when, which packages and versions, the digest, how it ended, and the
    seconds of each part of the work (`took`; `all` of them together). `group`: where, when it was not for everyone."""
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "packages": {c.package: c.version for c in changes},
            "digest": answer.digest if answer else None, "changed": len(answer.changes) if answer else None, "ended": ended,
            "seconds": round(took["all"], 2), "took": {part: round(seconds, 2) for part, seconds in took.items() if part != "all"}}
    if group:
        line["group"] = group
    os.makedirs(home, mode=0o700, exist_ok=True)
    path = os.path.join(home, "installs.jsonl")
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+", encoding="utf-8") as f:
        lines = f.readlines()[-(LOGGED - 1):] + [json.dumps(line) + "\n"]
        f.seek(0)
        f.writelines(lines)
        f.truncate()
