"""Are two answers the same? Times of now, numbers that count writes, and sealed places are not part of an answer; everything else is.

A difference has a sort: `access` when somebody gets or may do what they did not before, or the reverse; `answer` when the content or its
order differs; `words` when only the text of a refusal does.
"""
import datetime
import json
import re

TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?")
ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SEALED = re.compile(r"(?:c2\.[A-Za-z0-9_-]{20,}|gAAAA[A-Za-z0-9_=-]{40,})")
COMMIT = re.compile(r"\bgit:[0-9a-f]{12,40}\b")            # of the repository the kit made for itself
COUNTERS = {"seq", "fact", "lease", "lid", "tx", "ms", "seconds"}    # lid: the number the two halves of a link's fact share


def plain(value, names, now, key=None):
    """The answer with what may differ taken out: `names` turns an id into the name both brains know it by."""
    if key == "pool":
        return "<count>"                                     # connections come and go with the load of the machine
    if isinstance(value, dict):
        return {plain(k, names, now): plain(v, names, now, k) for k, v in value.items()}
    if isinstance(value, list):
        items = [plain(v, names, now, key) for v in value]
        return sorted(items, key=str) if key == "groups" else items      # the groups of a person are told in no order
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return "<count>" if key in COUNTERS or key == "id" else value
    text = COMMIT.sub("git:<commit>", SEALED.sub("<place>", value))
    text = ID.sub(lambda m: names.get(m[0], "<new id>"), text)
    return TIME.sub(lambda m: "<now>" if near(m[0], now) else m[0], text)


def near(text, now):
    try:
        at = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=datetime.timezone.utc)
    return abs((at - now).total_seconds()) < 86400


def sort_of(old, new):
    (was, before), (is_, after) = old, new
    if (was < 400) != (is_ < 400):
        return "access"
    if was != is_:
        return "access" if {was, is_} & {401, 403, 404} else "answer"
    if was >= 400:
        same = isinstance(before, dict) and isinstance(after, dict) and \
            {k: v for k, v in before.items() if k != "error"} == {k: v for k, v in after.items() if k != "error"}
        return "words" if same else "answer"
    return "access" if seen(before) != seen(after) else "answer"


def seen(answer):
    """The records an answer shows, in no order."""
    out = set()

    def look(value):
        if isinstance(value, dict):
            if isinstance(value.get("id"), str):
                out.add(value["id"])
            for v in value.values():
                look(v)
        elif isinstance(value, list):
            for v in value:
                look(v)
    look(answer)
    return out


def where(old, new, path=""):
    """The first place two values part, in words."""
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(set(old) | set(new)):
            if k not in old or k not in new:
                return "%s/%s only in the %s: %s" % (path, k, "old" if k in old else "new", short(old.get(k, new.get(k))))
            if old[k] != new[k]:
                return where(old[k], new[k], "%s/%s" % (path, k))
    if isinstance(old, list) and isinstance(new, list):
        if sorted(map(as_text, old)) == sorted(map(as_text, new)):
            return "%s: the same %d items in another order" % (path, len(old))
        for n, (a, b) in enumerate(zip(old, new)):
            if a != b:
                return where(a, b, "%s/%d" % (path, n))
        return "%s: %d in the old, %d in the new" % (path, len(old), len(new))
    return "%s: %s | %s" % (path or "/", short(old), short(new))


def as_text(value):
    return json.dumps(value, sort_keys=True)


def short(value):
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) < 160 else text[:157] + "..."


def differences(old, new):
    """[(sort, question, what)] over two recordings {question: (status, answer)}."""
    found = []
    for name in list(old) + [n for n in new if n not in old]:
        if name not in old or name not in new:
            found.append(("answer", name, "asked of only one brain"))
        elif tuple(old[name]) != tuple(new[name]):
            found.append((sort_of(old[name], new[name]), name, where([*old[name]], [*new[name]])))
    return found
