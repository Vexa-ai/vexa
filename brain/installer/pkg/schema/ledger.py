"""What a step's write and back sent, and what came of it: so the way back takes out what this file made, and nothing else.

    <file>.sent    a line before each batch goes out, with its changes, and a line for its answer. It holds values, as the plan does
    <file>.tries   the attempts, a line each (attempt())

A link that a write found there already (`existing` in the brain's answer) is not this file's, and a link that a way back took out is this
file's no more: when somebody makes it again by hand, it is theirs. A link of this file's that somebody took out and made again themselves,
with no way back in between, is not told apart. One that somebody took out is never made again by another write of the file: it is left
and listed (past()). A fact needs no such look, for none is ever taken back; nor does an edit, for the record's revision tells of it.

A batch whose answer was lost is cleared up at the start of the next write or back. When all that it asked for stands, the very same
batch goes out once more: the brain answers it from the receipt, and the receipt says which links were there before. Otherwise it is not
known what came of it, and a link of such a record is never taken out: it is left and listed. When only a part of what it asked for
stands, somebody may have taken out the rest, and that is not written again either. When nothing of it stands, the batch counts as one
that never arrived, and the lines are written: a batch that did arrive and was undone by hand whole is not told apart.

The very same batch of a way back always goes out once more. It only takes out what this file made, so nothing is lost when it is done only
now, and when it was done before the receipt says so. When the brain refuses it, it had not been done, and the way back begins afresh.
"""
import contextlib
import fcntl
import json
import os
import re
import uuid

from pkg.send import Refused
from .records import BUSY, TOO_MUCH, Unfit, body_of

NOT_KNOWN = "the brain never said whether this file's write did it: look at it by hand"
CHANGED_SINCE = "this file wrote it and it was changed since: a link it made was taken out, or what it goes to has ended, changed or is out of sight"
MISSING = ("not_found", "404")                  # the brain's words for a link that is not there
SAID = ("id", "existing", "replayed")           # what is kept of each result


@contextlib.contextmanager
def alone(folder):
    """no second run of a mover on the files of this folder meanwhile. The system lets go of it when the program ends, however it ends"""
    at = os.open(folder, os.O_RDONLY)
    try:
        try:
            fcntl.flock(at, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Unfit("another run is at work on the files in %s: nothing was done now" % folder)
        yield
    finally:
        os.close(at)


def start(records, path, way):
    """(these records with their writes noted, what is this file's by now) for a write or a back of the file"""
    sent = Sent(path)
    sent.refuse_lost()
    if way == "write":
        sent.append()                           # there from now on, empty while nothing was sent
    elif not sent.there:
        raise Unfit("%s.sent is not there: nothing of this file was written from here" % path)
    sent.clear_up(records)
    records.attempt = attempt(path, way)
    return Noted(records, sent, way), sent.ours()


class Noted:
    """the records of a brain, each write noted before it goes out and when it is answered"""

    def __init__(self, records, sent, way):
        self.records, self.sent, self.way = records, sent, way

    def __getattr__(self, name):
        return getattr(self.records, name)

    def write(self, ops):
        number = self.sent.ask(self.records.attempt, self.way, ops)
        try:
            results = self.records.write(ops)
        except Refused:
            self.sent.answer(number, "refused")
            raise
        self.sent.answer(number, "done", results)
        return results


class Sent:
    def __init__(self, path):
        self.path, self.asked, self.cut = path, [], False
        try:
            with open(path + ".sent", encoding="utf-8") as f:
                said = f.read()
        except FileNotFoundError:
            self.there = False
            return
        self.there, self.cut = True, bool(said) and not said.endswith("\n")
        for line in filter(None, said.split("\n")):
            if not line.startswith("{"):
                raise Unfit("%s.sent is in a form that is not known here: another version of this program wrote it, and nothing was done now" % path)
            try:
                line = json.loads(line)
            except ValueError:
                continue                        # cut short: a batch that never went out, or an answer that is not known
            if "ops" in line:
                self.asked.append(dict(line, came=None))
            else:
                self.asked[line["answer"]].update(came=line["came"], results=line.get("results"))

    def refuse_lost(self):
        if not self.there and any(way == "write" for _, way in tries_of(self.path)[1]):
            raise Unfit("%s.sent is lost, and %s.tries shows that this file was written from: what was sent is not known, and nothing was done now"
                        % (self.path, self.path))

    def ask(self, name, way, ops):
        """on the disk before the batch goes out -> its number"""
        self.asked.append({"attempt": name, "way": way, "ops": ops, "came": None})
        self.append({"attempt": name, "way": way, "ops": ops})
        return len(self.asked) - 1

    def answer(self, number, came, results=None):
        results = results and [{word: one[word] for word in SAID if word in one} for one in results]
        self.asked[number].update(came=came, results=results)
        self.append({"answer": number, "came": came, **({"results": results} if results else {})})

    def append(self, *lines):
        with os.fdopen(os.open(self.path + ".sent", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w", encoding="utf-8") as f:
            f.write(("\n" if self.cut and lines else "") + "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines))
            f.flush()
            os.fsync(f.fileno())
        self.there, self.cut = True, self.cut and not lines

    def clear_up(self, records):
        """says of each batch with no answer what came of it, as far as the records tell"""
        for number, one in enumerate(self.asked):
            if one["came"] is not None:
                continue
            if one["way"] == "back":
                records.attempt = one["attempt"]
                try:
                    self.answer(number, "done", records.write(one["ops"]))
                except Refused as refused:
                    self.answer(number, "nothing" if not_done(records, one["ops"], refused) else "unknown")
                continue
            standing = stands(records, one["ops"])
            if standing != "all":
                self.answer(number, "unknown" if standing == "some" else "absent")
                continue
            records.attempt = one["attempt"]
            try:
                results = records.write(one["ops"])
            except Refused:
                self.answer(number, "unknown")
                continue
            old = any(result.get("replayed") for result in results)
            self.answer(number, "done" if old or not any(result.get("existing") for result in results) else "unknown", results)

    def ours(self):
        """what this file's writes made and no way back of it has undone"""
        ours = Ours()
        for one in self.asked:
            if one["came"] in ("done", "unknown", "absent"):
                ours.count(one)
        return ours


class Ours:
    """ids: the records that the writes sent; links: {(src, dst, code)} made; edited: ids of the records edited; made: ids of the records
    made; unsure: ids of the records whose write has no answer; doubt: those of them of whose batch only a part stands"""

    def __init__(self):
        self.ids, self.links, self.edited, self.made, self.unsure, self.doubt = set(), set(), set(), set(), set(), set()

    def __contains__(self, record_id):
        return record_id in self.ids

    def past(self, record_id, code, way):
        """why a line of this record whose links are not all there is not written again; None when this file has not written it, or a way
        back undid it. code, way: the move's link"""
        if self.ends(record_id, code, way):
            return CHANGED_SINCE
        return NOT_KNOWN if record_id in self.doubt else None

    def ends(self, record_id, code, way):
        """the ends of this file's links of this code and direction on this record"""
        here, there = (0, 1) if way == "out" else (1, 0)
        return {link[there] for link in self.links if link[here] == record_id and link[2] == code}

    def count(self, one):
        results = one.get("results") or [{} for _ in one["ops"]]
        names = {op["as"]: result.get("id") for op, result in zip(one["ops"], results) if "as" in op}
        named = {names.get(op.get(end), op.get(end)) for op in one["ops"] for end in ("id", "node", "src", "dst")} - {None}
        if one["way"] == "write":
            self.ids |= named
        if one["came"] != "done":
            self.unsure |= named
            self.doubt |= named if one["came"] == "unknown" else set()
            if one["way"] == "back":                    # so whatever of it stands may be somebody else's by now
                self.links -= {(op["src"], op["dst"], op["kind"]) for op in one["ops"] if op["op"] == "unlink"}
                self.edited -= named
            return
        self.unsure -= named
        self.doubt -= named
        for op, result in zip(one["ops"], results):
            link = (names.get(op.get("src"), op.get("src")), names.get(op.get("dst"), op.get("dst")), op.get("kind"))
            if op["op"] == "link" and op["kind"] != "in":
                (self.links.discard if result.get("existing") else self.links.add)(link)
            elif op["op"] == "unlink":
                self.links.discard(link)
            elif op["op"] == "edit":
                (self.edited.add if one["way"] == "write" else self.edited.discard)(op["id"])
            elif op["op"] == "node":
                self.made.add(result.get("id"))


def of_this(sent, record_id):
    """whether this file's writes edited the record, and no way back has undone it;
    None: it is not known"""
    if record_id in sent.edited:
        return True
    return None if record_id in sent.unsure else False


def stands(records, ops):
    """how much of what a write's batch asked for is there now: "all", "some" or "none". A batch is done whole or not at all, so without all
    of it the batch did not land, or somebody changed it since. A fact tells nothing here: a batch of facts alone counts as none"""
    ids = {op[end] for op in ops for end in ("id", "src", "dst") if end in op}
    bodies, told = {op["as"]: op["body"] for op in ops if op["op"] == "node"}, []
    records.refresh(sorted(ids - set(bodies)))
    for op in ops:
        if op["op"] == "edit":
            told.append(edited(records, op))
        elif op["op"] == "link" and op["kind"] != "in":
            here, way, there = (op["dst"], "in", op["src"]) if op["src"] in bodies else (op["src"], "out", op["dst"])
            ends = [l["id"] for l in (records.get(here) or {}).get("links") or () if l.get("kind") == op["kind"] and l.get("dir") == way]
            told.append(there in ends or any(there in bodies and body_of(records.get(end) or {}) == bodies[there] for end in ends))
    return "none" if not any(told) else "all" if all(told) else "some"


def not_done(records, ops, refused):
    """whether a way back's batch, sent again and refused, had not been done before either. The brain looks for the receipt of an equal
    write first, so a link that is missing there says that there is none; a refusal that may have come before that look says nothing, and
    then the records tell, as far as all of the batch is still undone"""
    if refused.reason in (*MISSING, *BUSY, TOO_MUCH):
        return True
    unlinks, edits = [op for op in ops if op["op"] == "unlink"], [op for op in ops if op["op"] == "edit"]
    records.refresh(sorted({op["src"] for op in unlinks} | {op["id"] for op in edits}))
    there = lambda op: any(l["id"] == op["dst"] and l.get("kind") == op["kind"] and l.get("dir") == "out"
                           for l in (records.get(op["src"]) or {}).get("links") or ())
    return all(map(there, unlinks)) and not any(edited(records, op) for op in edits)


def edited(records, op):
    body = body_of(records.get(op["id"]) or {})
    return bool(body) and all(body.get(field) == value for field, value in (op.get("set") or {}).items()) and not set(op.get("unset") or ()) & set(body)


def tries_of(path):
    """(what <file>.tries says, its attempts as (name, way))"""
    try:
        with open(path + ".tries", encoding="utf-8") as f:
            said = f.read()
    except FileNotFoundError:
        said = ""
    return said, re.findall(r"^([0-9a-f]{32}) (write|back)$", said, re.M)     # a line cut short was never used


def attempt(path, way):
    """the attempt that this write or back of the file is of, by a name of its own; a new one is on the disk before anything is sent"""
    said, tries = tries_of(path)
    if tries and tries[-1][1] == way:
        return tries[-1][0]
    name = uuid.uuid4().hex
    with os.fdopen(os.open(path + ".tries", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w", encoding="utf-8") as f:
        f.write("%s%s %s\n" % ("\n" if said and not said.endswith("\n") else "", name, way))
        f.flush()
        os.fsync(f.fileno())
    return name
