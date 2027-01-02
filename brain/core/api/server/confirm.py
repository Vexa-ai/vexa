"""The page where a person says yes, on a host of its own.

    somebody may not do a thing themselves ──> it waits (nodes/yes.py) ──> the person sees here exactly what ──> yes: it is done, once
                                                                                                             └──> no: nothing is

What is asked was written by a program, and is shown as its words and never as ours. No script runs here. A yes holds for the very text that was seen: the
page carries its number and its hash, they are compared again when it is pressed, and the yes and what it allows are one write.
"""

import collections
import html
import json

from core.api.nodes import change_setting, packages, yes
from core.api.nodes.read import get_nodes
from core.api.nodes.settings import value_of
from core.api.request import outside
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal
from core.api.server.to_sign_in import sign_in_page
from core.api.signin.host import form_of, one
from core.api.signin.look import page, rows
from core.api.signin.pressed import form_field, pressed_here
from core.api.tools import call

MOVES = {"gains": "gets", "loses": "loses"}
RISKS = {"money": "This is about money: your yes may let more be spent.",
         "opens": "This may open something to others: who comes in, or what goes out to them.",
         "wall": "This is a part of what protects the Brain: a wrong value makes it weaker.",
         "deletes": "What is older than this goes for good, and nobody can bring it back. A shorter time begins a day after your yes; until then you can take it back."}
MANY = 40                           # more lines than this that are alike are told as one, with their number


def show(asked):
    """* What waits for this person's yes."""
    waiting = yes.what_waits(asked.caller, asked.parts["id"])
    shown = _install if waiting["what"] == "install" else _setting if waiting["does"]["name"] == "change_setting" else _tool
    try: inner = shown(asked.caller, waiting["does"], _who_asks(asked.caller, waiting))
    except Refusal as no:
        if no.why == "sign_in_again": return sign_in_page(asked.host, asked.request.path, again=asked.login)
        raise
    seen = {name: waiting[name] for name in ("id", "rev", "hash")}
    carried = form_field(asked.host, asked.login, "confirm", seen, int(outside.outside().clock()) + value_of("connect_minutes") * 60)
    return page("Do you want this?", "%s<form method=post action=/v1/confirm>%s<p class=do><button class=go name=answer value=yes>Yes, do it</button>"
                "<button name=answer value=no>No</button></p></form>" % (inner, carried))


def press(asked):
    """* The person pressed: it is done, or it is not. A second press finds that it was answered: `yes.note` stands in the same write and refuses it."""
    seen, answer = pressed_here(asked.host, asked.request, "confirm").what, one(form_of(asked.request), "answer")
    if answer not in ("yes", "no"): raise Refusal(400, "invalid", "Say yes or no.")
    waiting = yes.what_waits(asked.caller, seen["id"])
    if any(waiting[name] != seen[name] for name in seen): raise Refusal(409, "changed", "This is not what you saw any more. Open the page again.")
    if answer == "no":
        yes.say_no(asked.caller, waiting)
        return page("Not done", "<p>Nothing was changed. Whoever asked for it hears your no.</p>")
    try: _do(asked.caller, waiting)
    except Refusal as no:
        if no.why == "sign_in_again": return sign_in_page(asked.host, "/r/" + seen["id"], again=asked.login)
        raise
    return page("Done", "<p>You can close this page.</p>")


def _do(caller, waiting):
    """What was shown, by the door that was asked. The door notes the yes in its own write, also when all of it was there already."""
    do = packages.install if waiting["what"] == "install" else call.call_tool
    do(caller, **waiting["does"], request=waiting["request"], first=lambda base: yes.note(base, waiting, "yes"))


# ---- what is shown

def _who_asks(caller, waiting):
    """A key made by an installer or on the machine names no program: then it is the person themselves who stands there, and they did not ask."""
    if waiting["asked_by"] == caller.account: return "A program with a key of yours"
    return "«%s»" % (yes.who_asks(caller, waiting) or _names(caller, [waiting["asked_by"]]).get(waiting["asked_by"], waiting["asked_by"]))


def _tool(caller, does, who):
    """One call of a Tool: which one, on what, in which Group, and every word that was filled in."""
    tool, node, group = does["seen"].get("tool"), (does["seen"].get("open") or {}).get("id"), does["group"]
    names = _names(caller, [id for id in (tool, node, group) if id])
    lines = [("Tool", names.get(tool, does["name"])), *((name, names.get(id, id)) for name, id in (("On", node), ("In the Group", group)) if id)]
    return "<p>%s asks to do this in your name.</p>" % html.escape(who) + rows(lines + [(name, _plain(value)) for name, value in does["inputs"].items()])


def _setting(caller, does, who):
    """A change of a Setting: what it means, the old value and the new one, for whom it counts. Of a list, what comes and what goes: in a long one nobody finds it."""
    asked = does["inputs"]
    now = change_setting.look(caller, asked)
    if now.seen() != does["seen"]["was"]: raise Refusal(409, "changed", "Somebody set it since this was asked. It has to be asked again.")
    def called(id): return "«%s»" % _names(caller, [id]).get(id, id)
    whom = "the whole Brain" if now.at == ALL else "you alone" if now.at == caller.account else called(now.at)
    if asked.get("for"): whom = "%s, in %s" % (called(asked["for"]), whom)
    old, new, differ = now.value, asked.get("value"), ""
    if isinstance(old, list) and isinstance(new, list):
        differ = _list("New in the list", [_plain(one) for one in new if one not in old]) + _list("No more in the list", [_plain(one) for one in old if one not in new])
    becomes = "nothing of its own: what is set above it holds again, or else the usual value, %s" % _value(now.usual) if asked.get("take_back") else _value(new)
    values = [("In the list now", str(len(old))), ("After your yes", str(len(new)))] if differ else [("Now", _value(old)), ("After your yes", becomes)]
    return "<p>%s asks to change a Setting.</p>" % html.escape(who) + rows([("What it is", now.says), ("For", whom), *values, ("Its key", asked["key"])]) + differ \
        + ("<p><b>%s</b></p>" % RISKS[now.risks] if now.risks in RISKS else "")


def _value(value): return "none" if value is None else "yes" if value is True else "no" if value is False else "an empty list" if value == [] else _plain(value)


def _names(caller, ids):
    nodes = get_nodes(caller, ids, {"pieces": ["body"], "fields": ["title", "name"]})["nodes"] if ids else []
    return {node["id"]: node["body"].get("title") or node["body"].get("name") or node["id"] for node in nodes}


def _install(caller, does, who):
    """The very difference that was asked for. Is it another one by now, then a yes would be for something nobody looked at."""
    look = packages.install(caller, **{name: does[name] for name in ("packages", "group", "decided")}, try_only=True)
    if look["seen"] != does["seen"]: raise Refusal(409, "changed_since", "It is another difference by now. It has to be asked again.")
    if look["in_the_way"]: raise Refusal(409, "in_the_way", "Something is in the way of it now. It has to be asked again.")
    group = "everybody" if does["group"] == "all" else _names(caller, [does["group"]]).get(does["group"], does["group"])
    how_many = collections.Counter((change["package"], change["change"]) for change in look["changes"])
    access = ["%s %s: may %s %s" % (alike[0].get("who_said") or alike[0]["who"], MOVES[alike[0]["moves"]], alike[0]["may"], _which(alike))
              for alike in _together(look["access"], "who", "moves", "may", "kind")]
    return "<p>%s asks for your yes to an install.</p>%s%s%s%s%s%s%s" % (
        html.escape(who),
        rows([("For", group), *((package, "%d %s" % (number, change)) for (package, change), number in sorted(how_many.items()))]),
        _list("What the Packages say", [said for line in look["says"] for said in _contents(line["package"], line)]),
        _list("What they do outside, and their code", [said for line in look["contents"] for said in _contents("%s «%s»" % (line["package"], _said(line)), line)]),
        _list("Who may do what", access),
        _list("What to know", ["%s «%s»: %s" % (line["package"], _said(line), line["why"]) for part in ("later", "do_not_run") for line in look[part]]
              + ["%d of the %d Nodes of the Kind %s do not fit its new form: %s" % (line["misfits"], line["nodes"], line["kind"], line["why"]) for line in look["fit"] if line["misfits"]]
              + ["%s: %s has no %s any more" % (line["package"], line["kind"], ", ".join(line["fields"])) for line in look["takes_away"]]),
        _list("What goes and what is left, of what you see: there may be others",
              ["%s: «%s» goes, and %d Nodes of others are still tied to it" % (line["package"], _said(line), line["linked"]) for line in look["changes"] if line.get("linked")]
              + [_plain(line) for part in ("turns", "goes", "left", "used_below") for line in look[part]]),
        _list("Every change", ["%s: %s %s" % (alike[0]["package"], _how(alike[0]), _which(alike)) for alike in _together(look["changes"], "package", "change", "text", "kind")], closed=True))


def _contents(whose, line):
    """What a yes hangs on in one text, a line each. The rules and names in it are the Package's own words, and each line begins with whose they are."""
    code = line.get("code")
    return ["%s, new: %s" % (whose, said) for said in line.get("now", ())] + ["%s, no more: %s" % (whose, said) for said in line.get("no_more", ())] \
        + (["%s: its code is another, %d lines come and %d go" % (whose, code["come"], code["go"])] if code else [])


def _how(line): return line["change"] if line["change"] != "changed" else "changed, its text" if line.get("text") else "changed, only where it lies or what it is tied to"


def _together(lines, *by):
    """The lines in lists: one alone, and more than MANY that say the same in all of `by` together. Four hundred countries hide what else comes."""
    alike = {}
    for line in lines: alike.setdefault(tuple(line.get(name) for name in by), []).append(line)
    return [some for same in alike.values() for some in ([same] if len(same) > MANY else [[line] for line in same])]


def _which(alike):
    if len(alike) == 1: return "«%s»" % _said(alike[0])
    return "%d of the Kind %s: %s and %d more" % (len(alike), alike[0]["kind"], ", ".join("«%s»" % _said(line) for line in alike[:3]), len(alike) - 3)


def _said(line): return line.get("said") or line.get("name") or line["node"]


def _list(title, lines, closed=False):
    if not lines: return ""
    return "<details%s><summary>%s (%d)</summary><ul>%s</ul></details>" % ("" if closed else " open", title, len(lines), "".join("<li>%s</li>" % html.escape(line) for line in lines))


def _plain(value): return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
