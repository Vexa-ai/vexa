"""The one request, POST /v1/apply of brain-api.v1. It says exactly one of three things.

    look         {"releases": [...], "dry_run": true}               -> what would change, and the digest of that answer
    write        {"releases": [...], "digest": "41c0..."}           -> written, all of it, or refused
    write_only   {"releases": [...], "only": ["new", "changed"]}    -> written in one call, if no other kind of change would happen

A write also carries a `request_id` of its own. The brain writes once for one id, and answers it again when it is asked again.

When the brain has moved between a look and its write, its answer is another one, so its digest is too, and nothing is written.
"""



import urllib.parse


def origin_of(url, what="--brain"):
    """https://brain.example, or http on this machine only"""
    parts = urllib.parse.urlsplit(url.rstrip("/"))
    if parts.scheme not in ("https", "http") or not parts.netloc:
        raise SystemExit("%s is an origin such as https://brain.example" % what)
    if "@" in parts.netloc:
        raise SystemExit("%s: an address with no user or password in it" % what)
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("%s: https, or http on loopback" % what)
    return "%s://%s" % (parts.scheme, parts.netloc)


def same_origin(url, origin):
    """True when url has the scheme, host and port of origin (a default port written out or not)"""
    try:
        a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(origin)
        ports = {"https": 443, "http": 80}
        return (a.scheme, a.hostname, a.port or ports.get(a.scheme)) == (b.scheme, b.hostname, b.port or ports.get(b.scheme))
    except (ValueError, TypeError, AttributeError):
        return False


def posts_only_to(origin, url, what):
    """a credential goes only to the sign-in's own origin: else stop, naming both, before anything is sent"""
    if not isinstance(url, str) or not same_origin(url, origin):
        shown = url if isinstance(url, str) else repr(url)
        parts = urllib.parse.urlsplit(shown) if isinstance(url, str) else None
        there = "%s://%s" % (parts.scheme, parts.netloc) if parts and parts.scheme else shown
        raise SystemExit("the %s for the sign-in to %s is at another origin, %s: nothing was sent. Sign in again: "
                         "`python3 -m pkg signin --brain %s`" % (what, origin, there, origin))
    return url


import re


def tell(*lines, file=None):
    """Prints these, each on one line"""
    for line in lines:
        print(plain(line), file=file)


def plain(text):
    """The text with \\uXXXX for each character that does not print; the marks that turn the direction of writing are among those"""
    return "".join(c if c.isprintable() else numbered(c) for c in str(text))


def brief(text, most=300):
    """Somebody else's text inside a sentence of ours: not long, and with no run of spaces that would push its end to a line of its own"""
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text if len(text) <= most else text[:most] + "..."


def numbered(character):
    return re.sub("....", r"\\u\g<0>", character.encode("utf-16-be", "surrogatepass").hex())


import uuid
from dataclasses import dataclass, field, replace

from pkg.release import EVERYONE                         # a package is in force for everyone, unless a group or a collection is named
from .ports import Answer, Brain, NoAnswer, Refused

# more of a kind's records than this would not fit: refused until the kind is named with --accept-misfits
MOST_MISFITS = 0.10
PASSED_BY = "passed by"      # the stage of a record that does not fit and stays as it is: an erase left it, and nobody may change it
UNKNOWN = "it is not known whether this was written: put try before the same command to see whether anything is left to do"


@dataclass(frozen=True)
class Change:
    """One package as it should be. With no records it ends."""
    package: str
    version: str                                 # to end one: the version in force
    records: tuple[dict, ...] = ()               # all of them, as release/ makes them: {key, body, links, grants}
    uses: dict = field(default_factory=dict)     # {package: the versions it can work with}
    source: dict | None = None                   # install/source.py
    scope: str = EVERYONE
    notes: tuple[str, ...] = ()                  # what its author should know; it is not sent

    def body(self) -> dict:
        """As it is sent: `release` of brain-api.v1"""
        sent = {"package": self.package, "scope": self.scope, "version": self.version, "records": list(self.records)}
        if self.uses:
            sent["uses"] = self.uses
        if self.source:
            sent["source"] = self.source
        return sent


def look(brain: Brain, changes) -> Answer:
    """What these changes would do. Nothing is written."""
    return brain.apply({"releases": [c.body() for c in changes], "dry_run": True})


def write(brain: Brain, changes, digest) -> Answer:
    """Writes them if they still do what was looked at; Refused("changed_since") if not."""
    return settled(brain, changes, {"digest": digest})


def write_only(brain: Brain, changes, only) -> Answer:
    """Writes them if nothing but these kinds of change would happen; Refused("not_only_these") if more would."""
    return settled(brain, changes, {"only": sorted(only)})


def settled(brain, changes, how) -> Answer:
    """A write whose answer never came is sent once more under its own id: the brain answers what it did the first time, or does it now.
    An answer, a refusal too, is final and nothing is sent after it."""
    request = {"releases": [c.body() for c in changes], **how, "request_id": str(uuid.uuid4())}
    try:
        return brain.apply(request)
    except NoAnswer:
        pass                                     # nothing is known yet, so nothing is said
    try:
        return brain.apply(request)
    except (NoAnswer, Refused, SystemExit) as second:
        return looked_after(brain, changes, second)


def looked_after(brain, changes, second) -> Answer:
    """The first answer was lost, and `second` came instead of one to the same request. A refusal is no proof by itself: it is also what
    the brain says while the first is being written, since it has changed by then. So the brain is looked at. When nothing is left to
    do, the write was done. When only records that do not fit are left to move on, nobody knows: a write that was done moves them one
    stage and leaves them the next. One that is passed by never moves, so it leaves no doubt. Otherwise a refusal stands, and without one
    nobody knows, which is what is said, too, when that look has no answer."""
    try:
        now = look(brain, changes)
    except (NoAnswer, Refused, SystemExit):
        raise NoAnswer(UNKNOWN) from second
    left = now.changes or now.access or now.in_the_way
    if not (left or does_something(now)):
        return replace(now, late=True)
    if left and isinstance(second, Refused) and second.reason != "not_sent":      # a second not sent says nothing of the first
        raise second
    raise NoAnswer(UNKNOWN) from second


def does_something(answer: Answer) -> bool:
    """Whether anything would change, or did: a record that is passed by stays as it was"""
    return bool(answer.changes or answer.access or any(one["stage"] != PASSED_BY for one in answer.marked))


def too_many_misfits(answer: Answer, accepted=()) -> list[str]:
    """The kinds of which more than MOST_MISFITS of the records people have would not fit, but for those accepted by name. All that do not
    fit count, those passed by too, and none when nothing would change: the brain stops a write in one call by the same measure."""
    if not does_something(answer):
        return []
    return sorted(f["kind"] for f in answer.fit if f["misfits"] > MOST_MISFITS * f["records"] and f["kind"] not in accepted)
