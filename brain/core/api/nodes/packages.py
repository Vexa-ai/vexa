"""Installing, updating and taking out a Package.

The request, the answer and the words of refusal stand in shared/contracts/package. The database compares what came with what stands and writes the
difference (core_install). Here is asked what it cannot: whether the texts could work, and whether a person still has to say yes."""

import json
import re

from core.api.nodes import asked, settings, yes
from core.api.nodes.once import hash_of, number_of, once
from core.api.nodes.wrong import html_of, refuse_unsafe, refuse_unworkable, required_by, required_of
from core.api.request import time_limit
from core.api.request.forms import ALL, THE_WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

MOST_IN_FORCE = 200                              # Packages in one answer: each is a question of its own to the database
SECONDS_OF_THE_FIRST = 300                       # the most the database lets one write take (core/sql/create/database-users.sql), as in core/sql/nodes/settings.sql#install_seconds.most. In a Brain without Packages nobody works yet who would wait
MARK = re.compile(r"@(seed:|identity:|broker$|setup$)")
INSTALL = """SELECT core_install(packages => %s::json, at_group => %s, seen => %s, only_these => %s::text[], decided => %s::jsonb, try_only => %s)"""


class Looked(Exception):
    """A look: it was judged, and nothing of it is kept."""


def install(caller, packages=None, group="all", in_force=None, seen=None, only_these=None, decided=None, try_only=False, request=None, first=None):
    """* Puts Packages in, updates them, takes them out: looked at first, and then all or nothing. It answers one of three questions: what is in force
    (`in_force`), what would change (`try_only`), put it in (`seen` or `only_these`).

    first(base), given by the confirm page and never by a request, stands in the same write: the person's yes."""
    time_limit.begin(settings.value_of("install_seconds") if _any_installed() else SECONDS_OF_THE_FIRST)       # it compares every Node of the Kinds it changes
    at = ALL if group == "all" else asked.id_of(group, "group")
    if in_force is not None:
        if packages is not None:
            raise asked.refuse("ask what is in force, or send packages, and not both")
        return {"in_force": _in_force(caller, asked.words_of(in_force, "in_force", MOST_IN_FORCE), at)}
    if not isinstance(packages, list) or not packages or not all(isinstance(package, dict) for package in packages):
        raise asked.refuse("packages is a list of Packages, and it is not empty")
    try_only = asked.yes_or_no(try_only, "try_only")
    if try_only + (seen is not None) + (only_these is not None) != 1:
        raise asked.refuse("say one of three: try_only, seen or only_these")
    request = number_of(request, try_only)
    does = {"packages": packages, "group": group, "seen": seen, "only_these": only_these, "decided": decided}
    _refuse_wrong_texts(caller, packages)
    if try_only:
        return _look(caller, does, at)
    if (caller.only_look or caller.through == "machine") and seen is not None and request is not None:       # without these two there is nothing to say yes to, and the database refuses this key
        return _with_a_yes(caller, does, at, request)
    return _put_in(caller, does, at, request, first)


# ---- what is in force

def _in_force(caller, names, at):
    """These Packages and all they stand on: at this Group, or at the nearest one above."""
    found, to_ask = {}, list(names)
    with as_caller(caller) as base:
        last = {row.name: row.version for row in base.execute("SELECT name, version, at_group FROM core_packages_at(%s)", (at,)) if row.at_group == at}
        while to_ask:
            name = to_ask.pop()
            if name in found:
                continue
            if len(found) == MOST_IN_FORCE:
                raise Refusal(413, "too_big", "These stand on more than %d Packages. Ask for fewer." % MOST_IN_FORCE)
            [(version,)] = base.execute("SELECT core_version_of(%s, NULL, %s)", (name, at))
            found[name] = version
            to_ask += (version or {}).get("uses") or {}
    given = {name: _one_in_force(version, last.get(name)) for name, version in found.items() if version is not None}
    most = settings.value_of("answer_bytes")
    if len(json.dumps(given)) > most:
        raise Refusal(413, "too_big", "These Packages are more than one answer carries. Ask for fewer.", most=most)
    return given


def _one_in_force(version, last):
    """last: the number this very Group had last, when it is another one."""
    said = {"version": version["version"], "group": "all" if version["group"] == ALL else version["group"], "uses": version.get("uses") or {}, "gone": version["gone"]}
    if version.get("source"):                          # one without it says nothing of files
        said["source"] = version["source"]
        if not version["gone"]:
            said["files"] = version["files"]
    return {**said, "last": last} if last not in (None, version["version"]) else said


# ---- what would change, and putting it in

def _look(caller, does, at):
    """What would change: all is written, judged and taken back. By whatever key somebody came, the API looks as `tries`: the database asks for that, and refuses
    to keep what such a one wrote, so nothing stays whatever is forgotten here."""
    try:
        with as_caller(Caller(caller.account, "tries", caller.group, caller.until)) as base:
            look = _ask_database(base, does, at, try_only=True)
            raise Looked
    except Looked:
        return look


def _put_in(caller, does, at, request, first):
    """The write. The same request again is answered again, and not done again."""
    def do(base, turn):
        if first:
            first(base)
        return [_ask_database(base, does, at)]
    return once(caller, do, request, _hash(does, at))["results"][0]


def _ask_database(base, does, at, try_only=False):
    """core_install, in the time an install has: the database would cut off one statement sooner."""
    base.execute("SELECT set_config('statement_timeout', %s, true)", ("%dms" % max(1, time_limit.time_left() * 1000),))
    try:
        [(answer,)] = base.execute(INSTALL, (json.dumps(does["packages"]), at, None if try_only else does["seen"], None if try_only else does["only_these"],
                                             asked.as_json(does["decided"]), try_only))
    except Refusal as refusal:
        if refusal.why == "not_there":                            # a Package that never was here; elsewhere the word is said of a place in a text
            raise Refusal(404, "not_found", refusal.say) from refusal
        raise
    return answer


def _with_a_yes(caller, does, at, request):
    """For a key that may not do it itself, the installer's and that of a machine: nothing is written until the person says yes on the confirm page."""
    sent = _hash(does, at)
    waits = yes.how_it_stands(caller, request, sent)
    if waits and "done" in waits:
        return waits["done"][0]
    if waits:                                                     # they were asked, and the installer comes again every few seconds: nothing is compared before the press, which compares it
        return {"seen": does["seen"], **waits}
    look = _look(caller, does, at)                                # nobody is asked about what has changed since, or could not be written
    if look["seen"] != does["seen"]:
        raise Refusal(409, "changed_since", "It is another difference by now. Look at it again.", answer=look)
    if look["in_the_way"]:
        raise Refusal(409, "in_the_way", "Something is in the way.", answer=look)
    return {"seen": does["seen"], **yes.ask(caller, request, "install", does, sent)}


def _hash(does, at):
    """What the number of a request stands for. The same for whoever asked and for the page that does it."""
    return hash_of({**does, "group": at})


# ---- the texts

def _refuse_wrong_texts(caller, packages):
    """The texts as they stand in the request, before anything is compared. So nothing is read in somebody else's name. A Tool that gives a Right is no fault
    here: the look says it to the person, under `later`."""
    settings.values(fresh=True)
    if not all(isinstance(package.get("nodes") or [], list) for package in packages):
        raise asked.refuse("the nodes of a Package are a list")
    nodes = [(node.get("name"), node["body"]) for package in packages for node in package.get("nodes") or ()
             if isinstance(node, dict) and isinstance(node.get("body"), dict)]                      # one of another form the database refuses
    kinds = {body["name"]: body for _, body in nodes if body.get("kind") == "Kind" and isinstance(body.get("name"), str)}     # those that come with it
    for name, body in nodes:
        refuse_unworkable(_with_ids(body), lambda kind: _required_of(caller, kind, kinds), brought=_settings_brought(packages), name=name)
    with_html = [(name, body) for name, body in nodes if "<" in json.dumps(body)]
    if with_html:
        html = {kind: _html_fields(kinds[kind]) if kind in kinds else _html_of(caller, kind) for kind in {body.get("kind") for _, body in with_html} if kind}
        for name, body in with_html:
            refuse_unsafe(body, html.get(body.get("kind"), ()), name=name)


def _settings_brought(packages):
    """{key: its usual value} of the Settings these Packages bring. Without them a first install would let pass what the next one refuses, and what would never run."""
    return {"%s.%s" % (package["name"].lower(), node["body"]["key"]): node["body"].get("usual") for package in packages if isinstance(package.get("name"), str)
            for node in package.get("nodes") or () if isinstance(node, dict) and isinstance(node.get("body"), dict)
            and node["body"].get("kind") == "Setting" and isinstance(node["body"].get("key"), str)}


def _with_ids(value):
    """The same text with an id where a mark stands for one: the database puts the real ones in, and language wants to see an id there."""
    if isinstance(value, dict):
        return {name: _with_ids(inner) for name, inner in value.items()}
    if isinstance(value, list):
        return [_with_ids(inner) for inner in value]
    return ALL if isinstance(value, str) and MARK.match(value) else value


def _required_of(caller, kind, brought):
    """The fields a Kind requires, as it will be: by the text that comes with the request, or else by those in force."""
    if kind in brought:
        return required_by([(brought[kind].get("mode") == "refuse", brought[kind])])
    with as_caller(caller) as base:
        return required_of(base, kind)


def _html_fields(kind):
    """The fields a Kind that comes with the request calls HTML."""
    fields = kind.get("fields") if isinstance(kind.get("fields"), dict) else {}
    return {name for name, field in fields.items() if isinstance(field, dict) and field.get("html") is True}


def _html_of(caller, kind):
    """The same for a Kind that is in force already, or that the Brain itself knows."""
    with as_caller(caller) as base: return html_of(kind, base.execute("SELECT html FROM core_kind_named(%s)", (kind,)))


def _any_installed():
    with as_caller(THE_WORKER) as base: return any(True for _ in base.execute("SELECT 1 FROM core_packages_at(%s) LIMIT 1", (ALL,)))
