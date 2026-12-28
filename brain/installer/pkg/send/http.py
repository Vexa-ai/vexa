"""The Brain port over HTTP."""
import concurrent.futures
import json
import threading
import time
import urllib.parse

from pkg.release import ids
from pkg import core_body_max
from . import stored, transport
from .copies import Copies, revision
from .request import brief
from .ports import NAMING, Answer, NoAnswer, Refused
from .sign_in import SignedIn

WAIT = 110                 # seconds for the one answer: longer than the brain, or what is in front of it, gives a release
AGAIN = (2, 5, 10)         # seconds before a request the brain had no room for, or a read it did not answer, is sent again
TOO_LONG = ("bound", "lock_wait")     # the brain's reasons for a transaction that ran past a time bound, its own or while it waited for another's lock
BESIDE = "another_runs"    # the brain's reason while it takes another release: it takes one at a time
FREE, FREE_FOR = 2, 180    # seconds between two asks whether that one is done, and for how long it is asked
AT_ONCE = 50               # records in one answer
TOGETHER = 8               # keys of one read ahead: a release may be megabytes
BODY_BYTES = 1 << 20
LONGEST = 4000             # characters of a refusal's sentence
PARTS = ("changes", "access", "fit", "marked", "in_the_way")
BESIDE_IT = ("do_not_run", "used_below")     # what an answer may also say, no part of its digest
OPERATOR = "operator"      # whose the records are that hold for everyone


class Reads:
    """What is known of the brain's records until something is written; a write replaces it whole"""
    def __init__(self):
        self.held = {}             # {(whose, key): the text of its live or last record}
        self.absent = set()        # (whose, key) at which there is no record, live or ended
        self.none_live = set()     # (whose, key) at which there is no live record
        self.lists = {}            # {kind: what find() was asked for ahead}
        self.brought = None        # what every() worked out of the Installed records


class HttpBrain:
    def __init__(self, address=None, token_file=None, token=None, at=None, seconds=None):
        """`address`: --brain, else the environment's, else the one brain signed in to; with none, or several, it stops and says so.
        `token_file` or `token`: a token to use instead of the stored sign-in. Either is read once, and all that is asked here is asked
        by that one person. `at`: the id of a group; packages then come into force there. `seconds`: how long all its requests together
        may take, waits and asks again included; past it, NoAnswer. None: as long as each answer takes."""
        self.at, self.owners = at, None if at else [OPERATOR]
        self.address = stored.brain_origin(address)
        self.fixed = stored.token_in(token_file) if token_file else token
        self.signed_in = SignedIn(self.address)
        self.seconds, self.ends = seconds, time.monotonic() + seconds if seconds else None
        self.person, self.reads = None, Reads()
        self.once_known = threading.Lock()
        self.copies = None         # those on this machine, once it is known who asks; False when the brain does not say who that is

    def apply(self, request):
        """One POST to /v1/apply. A refusal is Refused, with the answer's `reason` and `error`; 503 is sent again, since nothing was
        written. One that ran past a time bound of the brain is not: it would run as long again and hold the same locks. An answer
        that never came whole is NoAnswer, and request.py settles it. While the brain takes another release it is asked again until
        that one is done, for FREE_FOR seconds, and none of these asks counts among the others."""
        until = time.monotonic() + self.left(FREE_FOR)
        if self.at:
            request = {**request, "at": self.at}
        if not request.get("dry_run"):
            self.reads = Reads()
        size, most = len(json.dumps(request).encode()), core_body_max()
        if size > most:                                 # the core closes such a request unread, which would look like no answer
            raise Refused("too_large", "these releases are %.1f MB in one request, over the %.1f MB the brain takes: install fewer "
                          "packages at once, givers first" % (size / 2**20, most / 2**20))
        for wait in (*AGAIN, None):
            status, body = self.ask("POST", "/v1/apply", request)
            while status == 503 and refused(status, body).reason == BESIDE and time.monotonic() < until:
                time.sleep(self.left(FREE))
                status, body = self.ask("POST", "/v1/apply", request)
            if status != 503 or wait is None or refused(status, body).reason in (BESIDE, *TOO_LONG):
                break
            time.sleep(self.left(wait))
        if status != 200:
            raise refused(status, body, self.at)
        if not isinstance(body, dict) or not isinstance(body.get("digest"), str) or any(not isinstance(body.get(p), list) for p in PARTS):
            raise NoAnswer("the answer lacks a part")
        return Answer(body["digest"], **{part: tuple(body[part]) for part in PARTS}, **{part: tuple(body.get(part) or ()) for part in BESIDE_IT})

    def left(self, most):
        """Seconds to wait at most: `most`, or what is left of `seconds` when that is less. NoAnswer when nothing is left."""
        if self.ends is None:
            return most
        left = self.ends - time.monotonic()
        if left <= 0:
            raise NoAnswer("no answer within the %d s it has" % self.seconds)
        return min(most, left)

    def whose(self):
        """Whose records are read, the nearest first: the group's where packages come into force, those of each group above it that this
        sign-in may see, the lowest first, and the operator's"""
        if self.owners is None:
            above, left = {}, [self.at]
            while left:
                group = left.pop()
                if group not in above:
                    above[group] = self.groups_of(group)
                    left += above[group]

            def all_above(group):
                seen, left = set(), list(above[group])
                while left:
                    one = left.pop()
                    if one not in seen:
                        seen.add(one)
                        left += above[one]
                return seen
            order = sorted(set(above) - {self.at}, key=lambda group: (-len(all_above(group)), group))
            self.owners = [ids.keeper_id(group) for group in (self.at, *order)] + [OPERATOR]
        return self.owners

    def groups_of(self, group):
        """The groups a group is a member of"""
        out, cursor = [], None
        while True:
            status, page = self.ask("GET", "/v1/walk?" + urllib.parse.urlencode(
                {"node": group, "kind": "member", "dir": "out", "lim": AT_ONCE, **({"cursor": cursor} if cursor else {})}))
            if status == 404 and group == self.at:
                raise Refused("no_group", "there is no group %s that this sign-in may see (--at)" % group)
            if status != 200:
                raise refused(status, page, self.at)
            out += [one["id"] for one in page["results"]]
            cursor = page.get("cursor")
            if not cursor:
                return out

    def read(self, key, ended=False, here=False):
        """The body of the live record at a key (`ended`: of an ended one when none is live), or None: the nearest one, or with `here` only
        that of the place where packages come into force. One that came back cut is Refused, never used in part. A record is asked for
        once in a run, until something is written."""
        over = None
        for whose in self.whose()[:1 if here else None]:
            body = self.read_of(whose, key, ended)
            if body is not None and not self.reads.held[whose, key][0]:
                return body
            over = over or body
        return over

    def read_of(self, whose, key, ended):
        ends, text = self.reads.held.get((whose, key), (True, None))
        if text is not None and (ended or not ends):
            return json.loads(text)
        if (whose, key) in self.reads.absent or (not ended and (whose, key) in self.reads.none_live):
            return None
        status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode({"of": whose, "key": key, "include": "body", **({"ended": 1} if ended else {})}))
        if status == 404:
            return None
        if status != 200:
            raise refused(status, body, self.at)
        if not body.get("nodes"):
            return None
        if len(body["nodes"]) != 1:
            raise Refused("not_asked", "asked for one record at %s, the brain answered %d" % (key, len(body["nodes"])))
        (node,) = body["nodes"]
        if "left_out" in node:
            raise Refused("cut", "%s came back in part" % key)
        if node.get("key") != key:
            raise Refused("not_asked", "asked for %s, the brain answered %s" % (key, brief(str(node.get("key")))))
        body = self.keep(whose, key, node)
        return body if ended or not node.get("ended") else None      # the brain gives an ended record by its key too, and marks it

    def keep(self, whose, key, node, copied=True):
        text = node["body"] if isinstance(node["body"], str) else json.dumps(node["body"])
        self.reads.held[whose, key] = (bool(node.get("ended")), text)
        at = revision(node)
        if copied and self.copies and at:
            self.copies.put(copy_name(whose, key), at, text)
        return json.loads(text)

    def ahead(self, keys):
        """Several records in one answer, and several answers at a time. At which revision each stands is asked first; one of which there
        is a copy at that revision is not brought. What the brain left unread or cut is asked for by read(), one at a time, when it is
        needed. Each request waits for the way to the brain and back, so what does not need another's answer is asked beside it."""
        left = [(whose, [key for key in dict.fromkeys(keys) if (whose, key) not in self.reads.held and (whose, key) not in self.reads.absent]) for whose in self.whose()]
        if not any(some for _, some in left):
            return
        with concurrent.futures.ThreadPoolExecutor(transport.AT_ONCE) as pool:
            known = pool.submit(self.known)
            stand = {}
            asked = [(whose, some) for whose, all_of_it in left for some in parts(all_of_it, AT_ONCE)]
            for (whose, _), (nodes, missing) in zip(asked, pool.map(lambda part: self.standing(*part), asked)):
                stand.update(((whose, node["key"]), node) for node in nodes)
                self.reads.absent.update((whose, key) for key in missing)
            copies = known.result()
            texts = pool.map(lambda at: copies.get(copy_name(*at), revision(stand[at])), stand) if copies else ()
            for at, text in zip(stand, texts):
                if text is not None:
                    self.reads.held[at] = (bool(stand[at].get("ended")), text)
            asked = [(whose, some) for whose, _ in left for some in parts([key for of, key in stand if of == whose and (of, key) not in self.reads.held], TOGETHER)]
            for (whose, _), (nodes, _) in zip(asked, pool.map(lambda part: self.some(*part), asked)):
                for node in nodes:
                    if "left_out" not in node:
                        self.keep(whose, node["key"], node)

    def known(self):
        """The copies of whoever asks, or None when the brain does not say who that is"""
        with self.once_known:
            if self.copies is None:
                try:
                    self.copies = Copies(self.address, self.me())
                except (Refused, NoAnswer, ValueError, KeyError):
                    self.copies = False              # asked once in a run: a brain that is slow to say it is not waited for again
                    return None
                self.copies.drop_unused()
            return self.copies or None

    def standing(self, whose, keys):
        """The same records without their bodies: which one is at a key, at which revision, and whether it has ended"""
        return self.some(whose, keys, include="meter")

    def some(self, whose, keys, include="body"):
        status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode(
            [("of", whose), ("ended", 1), ("include", include), *(("key", key) for key in keys)]))
        if status != 200:
            raise refused(status, body, self.at)
        if any(node.get("key") not in keys for node in body["nodes"]):
            raise Refused("not_asked", "the brain answered for keys that were not asked")
        return body["nodes"], body["missing"]

    def every(self, kind, leads=None, beside=(), here=False):
        """The bodies of the records of a kind that packages brought. Anyone may write a record that says it is one: an Installed record
        counts when it is the one at the key for that package in the names of a place that is read, another record when the same hands
        wrote it. Of a package in force at several places the nearest counts, and what it brought."""
        if self.reads.brought is None:
            places, installed, hands, nearest = self.whose(), [], {}, {}      # [(how far, body)], {who wrote: how far}, {package: how far}
            with concurrent.futures.ThreadPoolExecutor(transport.AT_ONCE) as pool:
                known, lists = pool.submit(self.known) if leads else None, {other: pool.submit(self.find, other) for other in beside}
                claims = [json.loads(one["body"]) for one in self.find("Installed", "package,release")]
                more = pool.submit(self.ahead, [key for claim in claims for key in leads(claim)]) if leads else None
                keys = sorted({"installed:" + str(claim.get("package")).lower() for claim in claims})
                asked = [(far, whose, some) for far, whose in enumerate(places) for some in parts(keys, AT_ONCE)]
                found = [(far, whose, node) for (far, whose, _), some in zip(asked, pool.map(lambda part: self.nodes(*part[1:]), asked)) for node in some]
                for one in (known, more):
                    if one:
                        one.result()
                self.reads.lists.update((other, found.result()) for other, found in lists.items() if not found.exception())     # asked again, and refused, where it is needed
            live = {(whose, node["key"]) for _, whose, node in found if not node.get("ended")}
            self.reads.none_live.update((whose, key) for whose in places for key in keys if (whose, key) not in live)
            for far, whose, node in found:
                if node.get("ended"):
                    continue
                body = self.keep(whose, node["key"], node, copied=False)
                hands.setdefault(node["by"], far)
                if nearest.setdefault(str(body.get("package")).lower(), far) == far:
                    installed.append((far, body))
            self.reads.brought = installed, hands, nearest
        installed, hands, nearest = self.reads.brought
        if kind == "Installed":
            return [body for far, body in installed if not here or far == 0]
        out = []
        for one in self.reads.lists[kind] if kind in self.reads.lists else self.find(kind):
            far, body = hands.get(one["by"]), json.loads(one["body"])
            if far is not None and nearest.get(str(body.get("package")).lower(), far) == far and not (here and far):
                out.append(body)
        return out

    def find(self, kind, fields=None):
        """Every live record of a kind this sign-in can see, page by page"""
        out, cursor = [], None
        while True:
            asked = {"kind": kind, "lim": AT_ONCE, "body_bytes": BODY_BYTES, **({"fields": fields} if fields else {}), **({"cursor": cursor} if cursor else {})}
            status, page = self.ask("GET", "/v1/find?" + urllib.parse.urlencode(asked))
            if status != 200:
                raise refused(status, page)
            out += page["results"]
            cursor = page.get("cursor")
            if not cursor:
                break
        if any("left_out" in one for one in out):
            raise Refused("cut", "a %s came back in part" % kind)
        return out

    def nodes(self, whose, keys):
        """The live records at these keys, whole"""
        status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode([("of", whose), ("include", "body"), *(("key", key) for key in keys)]))
        if status != 200:
            raise refused(status, body)
        if body.get("unread") or any("left_out" in node for node in body["nodes"]):
            raise Refused("cut", "the installed packages came back in part")
        return body["nodes"]

    def own(self, key):
        """The id of the record at a key in the names of whoever asks, at a group in its own. It is worked out here, so the record need not be there yet."""
        return ids.key_id(ids.keeper_id(self.at) if self.at else self.me(), key)

    def me(self):
        """The id of whoever asks"""
        if self.person is None:
            status, body = self.ask("GET", "/v1/whoami?" + urllib.parse.urlencode({"space": 0}))
            if status != 200:
                raise refused(status, body)
            self.person = body["caller"]
        return self.person

    def called(self, records):
        """{id: what it calls itself by}, of the records with these ids that this sign-in may see, ended ones too"""
        found = {}
        for at in range(0, len(records), AT_ONCE):
            left = records[at:at + AT_ONCE]
            while left:
                status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode(
                    {"ids": ",".join(left), "fields": ",".join(("kind", *NAMING)), "include": "body", "ended": 1}))
                if status != 200:
                    raise refused(status, body)
                found.update((node["id"], named(node)) for node in body["nodes"])
                unread = body.get("unread") or []
                if len(unread) >= len(left):
                    raise Refused("cut", "the brain read none of %d records" % len(left))
                left = unread
        return found

    def ask(self, method, path, body=None):
        """(status, the answer as JSON). What is only read is asked again when the brain, or a front before it, is away or its answer
        came cut."""
        for wait in (*AGAIN, None) if method == "GET" else (None,):
            status, text = self.once(method, path, body)
            try:
                answer = json.loads(text or b"{}")
            except ValueError as error:
                answer, why = None, str(error)
            else:
                why = "the brain answered %d" % status
            if answer is not None and status < 500:
                return status, answer
            if wait is not None:
                time.sleep(self.left(wait))
        if answer is None or status != 503:
            raise NoAnswer(why)
        return status, answer

    def once(self, method, path, body):
        """(status, the bytes of the answer). A stored sign-in that has run out is renewed once."""
        for renew in (False, True):
            token = stored.sendable(self.fixed or self.signed_in.token(renew), "the token for %s" % self.address)
            try:
                status, headers, text = transport.http(method, self.address + path, body, {"Authorization": "Bearer " + token, "Accept": "application/json"},
                                                       timeout=self.left(WAIT), resend=method == "GET", route=urllib.parse.urlsplit(path).path.rsplit("/", 1)[-1])
            except transport.NotSent as error:
                raise Refused("not_sent", str(error)) from error
            except (OSError, transport.Deadline, transport.Unparsed) as error:
                raise NoAnswer(str(error)) from error
            except ValueError:                              # its text may name a header, and one of them is the token
                raise NoAnswer("the request or its answer could not be read") from None
            if 300 <= status < 400:
                there = next((to for name, to in headers.items() if name.lower() == "location"), "no other address")
                raise Refused(str(status), "%s answered %d and names %s: nothing was sent there" % (self.address, status, brief(there)))
            if status != 401 or self.fixed:
                break
        return status, text


def parts(keys, most):
    return [keys[at:at + most] for at in range(0, len(keys), most)]


def copy_name(whose, key):
    """What the copy of a record is kept under: records of several places may stand at one key"""
    return key if whose == OPERATOR else "%s %s" % (whose, key)


def named(node):
    """The body of a node that was asked for its naming fields; {} when it has none or came cut"""
    body = node.get("body")
    try:
        body = json.loads(body) if isinstance(body, str) else body
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def refused(status, body, at=None):
    body = body if isinstance(body, dict) else {}
    why = str(body.get("error") or "the brain answered %d" % status)[:LONGEST]
    if "core_write_rule_yes" in why:
        why += ", a row that the owner of the database adds"
    elif status in (401, 403) and not at:
        why += "; an install is an operator's: name a file with an operator's token (--token-file)"
    return Refused(body.get("reason") or str(status), why, body.get("places") if isinstance(body.get("places"), list) else ())
