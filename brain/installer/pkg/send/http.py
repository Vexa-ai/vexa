"""The Brain port over HTTP."""
import concurrent.futures
import json
import time
import urllib.parse

from pkg.release import ids
from . import stored, transport
from .plain import brief
from .ports import NAMING, Answer, NoAnswer, Refused
from .sign_in import SignedIn

WAIT = 110                 # seconds for the one answer: longer than the brain, or what is in front of it, gives a release
AGAIN = (2, 5, 10)         # seconds before a request the brain had no room for, or a read it did not answer, is sent again
TOO_LONG = "bound"         # the brain's reason for a transaction that ran past its time bound
BESIDE = "another_runs"    # the brain's reason while it takes another release: it takes one at a time
FREE, FREE_FOR = 2, 180    # seconds between two asks whether that one is done, and for how long it is asked
AT_ONCE = 50               # records in one answer
TOGETHER, SIDE_BY_SIDE = 8, 6      # keys of one read ahead, and how many such reads run at a time: a release may be megabytes
BODY_BYTES = 1 << 20
LONGEST = 4000             # characters of a refusal's sentence
PARTS = ("changes", "access", "fit", "marked", "in_the_way")


class HttpBrain:
    def __init__(self, address=None, token_file=None, token=None):
        """`address`: --brain, else the environment's, else the one brain signed in to; with none, or several, it stops and says so.
        `token_file` or `token`: a token to use instead of the stored sign-in. Either is read once, and all that is asked here is asked
        by that one person."""
        self.address = stored.brain_origin(address)
        self.fixed = stored.token_in(token_file) if token_file else token
        self.signed_in = SignedIn(self.address)
        self.brought = self.person = None
        self.held = {}             # {key: the text of its live or last record}, until something is written

    def apply(self, request):
        """One POST to /v1/apply. A refusal is Refused, with the answer's `reason` and `error`; 503 is sent again, since nothing was
        written. One that ran past the brain's time bound is sent once more only: the bound counts the wait for a connection too, so
        a busy brain may answer so to a small request, but a request that is itself too long would run as long again and hold the
        same locks; an answer that never came whole is NoAnswer, and request.py settles it. While the brain takes another release it is
        asked again until that one is done, for FREE_FOR seconds, and none of these asks counts among the others."""
        too_long, until = 0, time.monotonic() + FREE_FOR
        if not request.get("dry_run"):
            self.held, self.brought = {}, None
        for wait in (*AGAIN, None):
            status, body = self.ask("POST", "/v1/apply", request)
            while status == 503 and refused(status, body).reason == BESIDE and time.monotonic() < until:
                time.sleep(FREE)
                status, body = self.ask("POST", "/v1/apply", request)
            if status == 503 and refused(status, body).reason == BESIDE:
                break
            too_long += status == 503 and refused(status, body).reason == TOO_LONG
            if status != 503 or wait is None or too_long == 2:
                break
            time.sleep(wait)
        if status != 200:
            raise refused(status, body)
        if not isinstance(body, dict) or not isinstance(body.get("digest"), str) or any(not isinstance(body.get(p), list) for p in PARTS):
            raise NoAnswer("the answer lacks a part")
        return Answer(body["digest"], **{part: tuple(body[part]) for part in PARTS})

    def read(self, key, ended=False):
        """The body of the operator's live record at a key (`ended`: of an ended one too), or None. One that came back cut is Refused,
        never used in part. A record is asked for once in a run, until something is written."""
        ends, text = self.held.get(key, (True, None))
        if text is not None and (ended or not ends):
            return json.loads(text)
        status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode({"of": "operator", "key": key, **({"ended": 1} if ended else {})}))
        if status == 404:
            return None
        if status != 200:
            raise refused(status, body)
        if not body.get("nodes"):
            return None
        (node,) = body["nodes"]
        if "left_out" in node:
            raise Refused("cut", "%s came back in part" % key)
        return self.keep(key, node)

    def keep(self, key, node):
        text = node["body"] if isinstance(node["body"], str) else json.dumps(node["body"])
        self.held[key] = (bool(node.get("ended")), text)
        return json.loads(text)

    def ahead(self, keys):
        """Several records in one answer, and several answers at a time. What the brain left unread or cut is asked for by read(), one
        at a time, when it is needed."""
        left = [key for key in dict.fromkeys(keys) if key not in self.held]
        parts = [left[at:at + TOGETHER] for at in range(0, len(left), TOGETHER)]
        with concurrent.futures.ThreadPoolExecutor(SIDE_BY_SIDE) as pool:
            for nodes in pool.map(self.some, parts):
                for node in nodes:
                    if "left_out" not in node:
                        self.keep(node["key"], node)

    def some(self, keys):
        status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode([("of", "operator"), ("ended", 1), *(("key", key) for key in keys)]))
        if status != 200:
            raise refused(status, body)
        return body["nodes"]

    def every(self, kind):
        """The bodies of the records of a kind that packages brought. Anyone may write a record that says it is one: an Installed record
        counts when it is the one at the operator's key for that package, another record when the same hands wrote it."""
        if self.brought is None:
            keys = sorted({"installed:" + str(json.loads(one["body"]).get("package")).lower() for one in self.find("Installed", "package")})
            nodes = [node for at in range(0, len(keys), AT_ONCE) for node in self.nodes(keys[at:at + AT_ONCE])]
            self.brought = [self.keep(node["key"], node) for node in nodes], {node["by"] for node in nodes}
        bodies, hands = self.brought
        return bodies if kind == "Installed" else [json.loads(one["body"]) for one in self.find(kind) if one["by"] in hands]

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

    def nodes(self, keys):
        """The operator's live records at these keys, whole"""
        status, body = self.ask("GET", "/v1/nodes?" + urllib.parse.urlencode([("of", "operator"), *(("key", key) for key in keys)]))
        if status != 200:
            raise refused(status, body)
        if body.get("unread") or any("left_out" in node for node in body["nodes"]):
            raise Refused("cut", "the installed packages came back in part")
        return body["nodes"]

    def own(self, key):
        """The id of the record at a key in the names of whoever asks. It is worked out here, so the record need not be there yet."""
        if self.person is None:
            status, body = self.ask("GET", "/v1/whoami?" + urllib.parse.urlencode({"space": 0}))
            if status != 200:
                raise refused(status, body)
            self.person = body["caller"]
        return ids.key_id(self.person, key)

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
                time.sleep(wait)
        if answer is None or status != 503:
            raise NoAnswer(why)
        return status, answer

    def once(self, method, path, body):
        """(status, the bytes of the answer). A stored sign-in that has run out is renewed once."""
        for renew in (False, True):
            token = stored.sendable(self.fixed or self.signed_in.token(renew), "the token for %s" % self.address)
            try:
                status, headers, text = transport.http(method, self.address + path, body, {"Authorization": "Bearer " + token, "Accept": "application/json"},
                                                       timeout=WAIT, resend=method == "GET")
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


def named(node):
    """The body of a node that was asked for its naming fields; {} when it has none or came cut"""
    body = node.get("body")
    try:
        body = json.loads(body) if isinstance(body, str) else body
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def refused(status, body):
    body = body if isinstance(body, dict) else {}
    why = str(body.get("error") or "the brain answered %d" % status)[:LONGEST]
    if "core_write_rule_yes" in why:
        why += ", a row that the owner of the database adds"
    elif status in (401, 403):
        why += "; an install is an operator's: name a file with an operator's token (--token-file)"
    return Refused(body.get("reason") or str(status), why)
