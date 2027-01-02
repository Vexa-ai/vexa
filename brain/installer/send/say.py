"""The answer in plain words. What is wrong is the Brain's own sentence. Added here is only the next step, which the installer knows."""
import json
import re

from installer import Refused

COMMAND = "python3 -m installer.pkg"
NEXT = {
    "changed_since": "look again, and say what you saw then",
    "sign_in": "sign in: %s sign_in --brain <address>" % COMMAND,
    "sign_in_again": "sign in again just before: this Group asks for it",
    "too_big": "install fewer Packages at once, those that others stand on first",
}
NEXT_IN_THE_WAY = {
    "needs": "if a Package is missing: install it in the same command",
    "older": "to return to an earlier version: %s back {package}@<version>" % COMMAND,
}
MANY = 40                                                   # more lines than this that are alike are said as one, with their number, as in core/api/server/confirm.py#MANY
SIGN = {"new": "+", "changed": "~", "gone": "-", "back": "+"}


def say(answer):
    """One line for each thing: what the Packages say, what comes and goes, where it sends something, whose access moves, what becomes of what people have, and what is in the way"""
    if isinstance(answer, Refused): return refusal(answer)
    if answer.confirm: return ["nothing is written yet. Say yes here: " + plain(answer.confirm)]
    lines = [line for one in answer.says for line in contents(one["package"], one)]
    lines += ["%s %s: %s%s" % (SIGN[one["change"]], one["package"], which(one, *more), "" if one["change"] != "changed" or one.get("text") else ", only where it lies or what it is tied to")
              for one, *more in together(answer.changes, "package", "change", "text", "kind")]
    lines += [line for one in answer.contents for line in contents("%s: %s" % (one["package"], called(one)), one)]
    lines += ["%s %s the Right to %s %s" % (brief(one.get("who_said") or one["who"], 80), one["moves"], one["may"], which(one, *more))
              for one, *more in together(answer.access, "who", "moves", "may", "kind")]
    lines += ["later, and not now: %s: %s" % (called(one), one.get("why") or one["what"]) for one in answer.later]
    lines += of_what_people_have(answer)
    lines += ["%s does not run at this Group: %s" % (called(one), one["why"]) for one in answer.do_not_run]
    lines += ["%s: %d Packages at Groups below still use it" % (one["package"], one["packages"]) for one in answer.used_below]
    for one in answer.in_the_way:
        lines.append("in the way of %s: %s" % (one["package"], one["why"]))
        lines += ["  " + step for step in next_steps(one, answer)]
    lines += ["the Brain also says %s: %s" % (name, json.dumps(said, ensure_ascii=False)) for name, said in answer.more.items()]
    return [plain(line) for line in lines or ["nothing had to change"]]


def refusal(no):
    lines = say(no.answer) if no.answer else []
    step = "to put in exactly this: the same command with --seen %s in place of --only" % no.answer.seen if no.reason == "not_only_these" and no.answer else NEXT.get(no.reason)
    return lines + [plain(line) for line in [str(no), *(["  " + step] if step else [])]]


def contents(whose, one):
    """what a yes hangs on in one text: what is new in it, what it says no more, and how much of its code moved"""
    code = one.get("code")
    lines = ["%s, new: %s" % (whose, said) for said in one.get("now", ())] + ["%s, no more: %s" % (whose, said) for said in one.get("no_more", ())]
    return lines + (["%s: its code is another, %d lines come and %d go" % (whose, code["come"], code["go"])] if code else [])


def together(lines, *by):
    """the lines in lists: one alone, and more than MANY that say the same in all of `by` together. Four hundred countries hide what else comes"""
    alike = {}
    for line in lines: alike.setdefault(tuple(line.get(name) for name in by), []).append(line)
    return [some for same in alike.values() for some in ([same] if len(same) > MANY else [[line] for line in same])]


def which(one, *more):
    if not more: return called(one)
    return "%d of the Kind %s: %s and %d more" % (1 + len(more), one["kind"], ", ".join(map(called, [one, *more[:2]])), len(more) - 2)


def called(one):
    """what it is called, in quotes, for anybody may have named it; and its name in the Package, else its id"""
    name = one.get("name") or one.get("node")
    return "%s (%s)" % (json.dumps(brief(one["said"], 80), ensure_ascii=False), name) if one.get("said") else str(name)


# ---- What becomes of what people have

BECOMES = {"stay": "they stay, to be read", "move": "they move to the Kind that takes them", "go": "they end, and are kept %s days more", None: "nobody has said what becomes of them"}


def of_what_people_have(answer):
    lines = ["%d of the %d Nodes of the Kind %s do not fit its new form%s" % (one["misfits"], one["nodes"], one["kind"], ": " + brief(one["why"]) if one.get("why") else "")
             for one in answer.fit if one["misfits"]]
    lines += ["%s: %s goes, and %d Nodes of others are still tied to it" % (one["package"], called(one), one["linked"]) for one in answer.changes if one.get("linked")]
    lines += ["%s: %s no longer has %s. What people wrote there stays, and is not shown" % (one["package"], one["kind"], ", ".join(one["fields"])) for one in answer.takes_away]
    lines += ["%s: %d of %s have the old form and are turned%s%s" % (one["package"], one["nodes"], one["kind"], " by %s" % one["by"] if one.get("by") else "",
                                                                     "; %d cannot be" % one["left"] if one["left"] else "") for one in answer.turns if "nodes" in one]
    lines += ["%s: %d links of %s go the other way from now on" % (one["package"], one["links"], one["kind"]) for one in answer.turns if "links" in one]
    lines += ["%s: the new term of %s takes away for good %d earlier texts and %d ended Nodes, and ends %d" % (one["package"], one["kind"], *(one["goes"][what] for what in ("texts", "nodes", "ends")))
              for one in answer.goes]
    return lines + [left_behind(one) for one in answer.left]


def left_behind(one):
    becomes = BECOMES[one.get("do")]
    said = "%s: %d of %s are left, and no Package has this Kind any more: %s" % (one["package"], one["nodes"], one["kind"], becomes % one["days"] if "%s" in becomes else becomes)
    if one.get("advice"): said += "; the Package advises %s" % one["advice"]
    if one.get("theirs"): said += "; %d of them people wrote for themselves, and those stay with them" % one["theirs"]
    return said


def next_steps(one, answer):
    """for what a person decides, the words to add to the command, with the numbers they saw"""
    if one["what"] == "left": return [step for it in answer.left if (it["package"], it["kind"]) == (one["package"], one.get("name")) for step in to_decide(it)]
    return [NEXT_IN_THE_WAY[one["what"]].format(package=one["package"])] if one["what"] in NEXT_IN_THE_WAY else []


def to_decide(it):
    decide, takers, may_end = "--decide %s:%s=" % (it["package"], it["kind"]), it.get("takers") or (), it["nodes"] - (it.get("theirs") or 0)
    steps = ["they stay, to be read: %sstay:%d" % (decide, it["nodes"])]
    if len(takers) == 1: steps.append("they move to %s: %smove:%d" % (takers[0], decide, it["nodes"]))
    if may_end: steps.append("%d end: %sgo:%d:<days they are kept>" % (may_end, decide, may_end))
    return steps


# ---- Text of others, on one's screen

def plain(text):
    """A sign that does not print is written out: it could turn the line round, or hide a part of it"""
    return "".join(sign if sign.isprintable() else "\\u%04x" % ord(sign) for sign in str(text))


def brief(text, most=300):
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text if len(text) <= most else text[:most] + "..."
