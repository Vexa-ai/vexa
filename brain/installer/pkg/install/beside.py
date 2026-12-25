"""What packages add to one list or one page, side by side: how many, and each once."""
import json

from pkg.read import Refused
from pkg.words import HOME_MAX, JOINED_MAX, contributions_of, names_of, section_titles_of


def check_beside(manifest, parts, others_of, target_of):
    """the merged limits, against what other packages have contributed (add_contributions checked the target's own and this
    package's): on one list at most JOINED_MAX joined columns and each key once; on one page each section title once; on the home at
    most HOME_MAX boxes, each key once. Read only
    when the release contributes, or draws a list or page others may contribute to.
    others_of(): {(slot, on): [(name, package)]} of every other package; target_of(on): the joined columns that Type's own list draws."""
    mine = contributions_of(parts)
    own = {}                                            # this release's own Types: their joined keys and section titles
    for path, content in parts.items():
        if path.startswith("types/") and not path.endswith(".seed.json"):
            body = json.loads(content)
            own[("columns", "type:" + body["name"])] = joined_keys(body)
            own[("section", "type:" + body["name"])] = section_titles_of((body.get("composition") or {}).get("page"))
    if not mine and not any(own.values()):
        return
    others = others_of()
    if not others:
        return
    for (slot, on), names in sorted(own.items()):
        theirs = others.get((slot, on)) or []
        clash = sorted({n for n, _ in theirs if n in names})
        if clash:
            raise Refused("%s: %s on %s: %s also added at its extension point by %s: each is there once" % (manifest["package"], slot, on,
                          ", ".join(clash), ", ".join(sorted({p for n, p in theirs if n in clash}))))
        if slot == "columns" and names and len(names) + len(theirs) > JOINED_MAX:
            raise Refused("%s: %s would draw %d joined columns with what %s add: at most %d" % (
                manifest["package"], on, len(names) + len(theirs), ", ".join(sorted({p for _, p in theirs})), JOINED_MAX))
    added = {}
    for key, body in sorted(mine.items()):
        added.setdefault((body["slot"], body["on"]), []).extend(names_of(body) or [])
    for (slot, on), names in sorted(added.items()):
        theirs = others.get((slot, on)) or []
        clash = sorted({n for n, _ in theirs if n in names})
        if clash:
            raise Refused("%s: %s %s on %s already contributed by %s: each is there once" % (
                manifest["package"], {"columns": "column", "home": "home box"}.get(slot, "section"), ", ".join(clash), on,
                ", ".join(sorted({p for n, p in theirs if n in clash}))))
        if slot == "home" and len({n for n, _ in theirs}) + len(names) > HOME_MAX:
            raise Refused("%s: the home would draw %d boxes (others' %d, this release's %d): at most %d" % (
                manifest["package"], len({n for n, _ in theirs}) + len(names), len({n for n, _ in theirs}), len(names), HOME_MAX))
        if slot == "columns":
            target_own = target_of(on)
            total = len(target_own) + len(theirs) + len(names)
            if total > JOINED_MAX:
                raise Refused("%s: %s would draw %d joined columns (its own %d, others' %d, this release's %d): at most %d" % (
                    manifest["package"], on, total, len(target_own), len(theirs), len(names), JOINED_MAX))


def joined_keys(body):
    return [c.get("key") for c in ((body.get("list_view") or {}).get("joined") or {}).get("columns") or [] if isinstance(c, dict)]
