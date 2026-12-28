"""The people, groups and records an answer speaks of, in words. The answer holds their ids.

A record that the request itself carries is named by its key and its own body: at a look it is not there yet. The others are asked for
in one read. A name that somebody gave stands in quotes and never alone, so that a group called "everyone" is not taken for everyone.
"""
import json
import re

from pkg.release import EVERYONE, OPERATORS, ids
from .request import brief
from .ports import NAMING

AN_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
LONGEST = 80                                         # characters of a name
A_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")


def names_in(brain, answer, changes) -> dict[str, str]:
    """{id: words} for everyone and everything in the answer's `access`, and for each record in its `changes` that the brain names by its id: one
    that goes, or one that others filed and that comes into force"""
    spoken = {one[end] for one in answer.access for end in ("who", "record")}
    spoken |= {one["key"] for one in answer.changes if AN_ID.fullmatch(one["key"])}
    if not spoken:
        return {}
    words = {EVERYONE: "everyone", brain.own(OPERATORS): "the operators' group"}
    if brain.at:                                     # at a group the operators' part is its keeper's, whom nobody signs in as
        words[ids.keeper_id(brain.at)] = "whoever keeps this group's packages"
    for change in changes:
        for record in change.records:
            words.setdefault(id_of(record, brain.own), described(record["body"], record["key"]))
    asked = sorted(spoken - set(words))
    found = brain.called(asked) if asked else {}
    words.update((one, described(found[one], one) if one in found else "a record that this sign-in may not see (%s)" % one) for one in asked)
    return words


def id_of(record, own):
    """Where the brain writes a record of a release"""
    key = ids.with_ids(record["key"], own)
    return ids.space_key_id(own(record["space"]), key) if record.get("space") else own(key)


def described(body, at):
    """`"Deals" (Collection collection:deals)`, or `a record (Collection collection:deals)` when it has no name"""
    kind = brief(body.get("kind") or "record", LONGEST)
    kind = kind if A_WORD.fullmatch(kind) else quoted(kind)
    name = next((body[word] for word in NAMING if isinstance(body.get(word), str) and body[word]), None)
    return "%s (%s %s)" % (quoted(name), kind, at) if name else "a record (%s %s)" % (kind, at)


def quoted(text):
    return json.dumps(brief(text, LONGEST), ensure_ascii=False)
