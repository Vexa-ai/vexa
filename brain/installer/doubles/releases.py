"""The stand-in brain as the installer meets it: POST /v1/apply in memory (brain-api.v1), and the records a release left.

It is the stand-in of brain.py with one more side. It answers what follows from the request and from what it holds; brain.NOT_CHECKED
names what it leaves open.
"""
import copy
import hashlib
import json

from pkg.install import above, satisfies
from pkg.release import ids
from pkg.send import Answer, NoAnswer, Refused
from .brain import FakeBrain

ALREADY_HERE = {"operator:group", "operator:connections"}      # records every brain has before its first package
ANCHOR = "automations:"      # a package's automations, a name with no record of its own: the identity they run as is named by it
UNIQUE = {"Type": "type", "Kind": "kind", "Tool": "tool", "Connection": "connection", "Flow": "flow"}


class StandInBrain(FakeBrain):
    """The Brain port (pkg/send/ports.py), and what a page and a tool need."""

    def __init__(self):
        super().__init__()
        self.at = None             # it knows one place, everyone
        self.in_force = {}         # package: {version, uses, records: {key: id}, source}
        self.lost = []             # what happens to the next requests to write: "answer" or "request"
        self.receipts = {}         # request id: (what was sent, its answer)
        self.left = {}             # kind: (its records, how many of them do not fit); an erase left those, and nobody may change them
        for key in ALREADY_HERE:
            self.add(key, {"kind": "Collection", "name": key})

    # ---- the installer's side
    def apply(self, request) -> Answer:
        """The releases in order, on a copy. The copy is kept only for a write that nothing stands in the way of, and whose `digest` is
        this answer's or whose `only` names every kind of change it holds."""
        if self.lost and not request.get("dry_run") and self.lost[0] == "request":
            self.lost.pop(0)
            raise NoAnswer("the request never came")
        rid, sent = request.get("request_id"), json.dumps(request, sort_keys=True)
        if rid in self.receipts:
            if self.receipts[rid][0] != sent:
                raise Refused("request_reused", "request_id was sent before with another write")
            return self.answered(self.receipts[rid][1])
        after = copy.deepcopy(self)
        changes, in_the_way = [], []
        for release in request["releases"]:
            in_the_way += after.stands_in_the_way(release, request["releases"])
            changes += after.put_in_force(release)
        in_the_way += after.leads_nowhere(request["releases"])
        fit, passed = self.against(request["releases"])
        parts = {"changes": changes, "access": [], "fit": fit, "marked": passed, "in_the_way": in_the_way}
        answer = Answer(hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest(), **{name: tuple(part) for name, part in parts.items()})
        if request.get("dry_run"):
            return answer
        if "digest" in request and request["digest"] != answer.digest:
            raise Refused("changed_since", "this brain has changed since you looked: look again")
        if in_the_way:
            raise Refused("in_the_way", in_the_way[0]["why"])
        named = {one["change"] for one in changes} | {"misfits" for one in fit if changes and one["misfits"] * 10 > one["records"]}
        if "only" in request and named - set(request["only"]):
            raise Refused("not_only_these", "this would do more than was named")
        if rid:
            after.receipts[rid] = (sent, answer)
        self.__dict__.update(after.__dict__)
        return self.answered(answer)

    def answered(self, answer):
        if self.lost:
            self.lost.pop(0)
            raise NoAnswer("no answer came")
        return answer

    def read(self, key, ended=False, here=False):
        """The body of the live record at a key, of an ended one too when asked; None when there is none"""
        at = self.sid(key)
        return json.loads(self.records[at]["body"]) if at in self.records and (ended or at not in self.ended) else None

    def ahead(self, keys):
        """Nothing here is far away"""

    def every(self, kind, leads=None, beside=(), here=False):
        """The live bodies of a kind that packages brought"""
        ids = {at for one in self.in_force.values() for at in one["records"].values()} - set(self.ended)
        bodies = [json.loads(self.records[at]["body"]) for at in sorted(ids)]
        return [body for body in bodies if body.get("kind") == kind]

    def own(self, key):
        """The id of the record at a key in the names of whoever asks"""
        return self.sid(key)

    def called(self, records):
        """{id: body}, of the records there are"""
        return {at: json.loads(self.records[at]["body"]) for at in records if at in self.records}

    # ---- what can go wrong
    def lose_next(self, *what):
        """For each: "answer", a write is done and its answer never comes; "request", it never reaches the brain"""
        self.lost = list(what)

    def change_meanwhile(self, key, body):
        """Somebody else writes between a look and a write"""
        self.add(key, body)

    # ---- inside
    def id_of(self, key, group=None):
        """The id of the record at a key, in the group's names or in the caller's; a key may hold a name itself"""
        if key == "@broker":
            return self.broker_id
        if key.startswith("@identity:"):
            return self.sid("automation-identity:" + self.sid(key[len("@identity:"):]))
        key = self.with_ids(key)
        return ids.space_key_id(self.id_of(group), key) if group else self.sid(key)

    def with_ids(self, value):
        """The same value with an id wherever a name stood"""
        if isinstance(value, dict):
            return {self.with_ids(k): self.with_ids(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.with_ids(v) for v in value]
        return ids.with_ids(value, self.sid) if isinstance(value, str) else value

    def against(self, releases):
        """(fit, marked): the records in `left`, against each kind that these releases describe"""
        fit, passed = [], []
        for release in releases:
            for kind in sorted({one["body"]["name"] for one in release["records"] if one["body"].get("kind") == "Kind"} & set(self.left)):
                records, misfits = self.left[kind]
                fit.append({"kind": kind, "records": records, "misfits": misfits, "why": "it lacks a field"})
                passed += [{"package": release["package"], "record": "%s:%d" % (kind, n), "stage": "passed by", "why": ["nobody may change it since an erase"]}
                           for n in range(misfits)]
        return fit, passed

    def links_of(self, record, at):
        links = {(at, one.get("dst") or self.id_of(one["dst_key"], one.get("dst_space")), one["kind"]) for one in record.get("links", ())}
        return links | {(one.get("holder") or self.id_of(one["holder_key"], one.get("holder_space")), at, one["kind"]) for one in record.get("grants", ())}

    def put_in_force(self, release):
        """Writes one release; [{package, key, change}] of what that changed"""
        package, changes = release["package"], []
        held = self.in_force.get(package, {"records": {}})["records"]
        now = {}
        for record in release["records"]:
            at = now[record["key"]] = self.id_of(record["key"], record.get("space"))
            body, links = record["body"] if record.get("literal") else self.with_ids(record["body"]), self.links_of(record, at)
            old = self.records.get(at)
            before = json.loads(old["body"]) if old else None
            if old and record.get("once"):
                body = {**before, **{field: body[field] for field in record.get("owns", ()) if field in body}}
            if before == body and links <= self.links and at not in self.ended:
                continue
            changes.append({"package": package, "key": record["key"], "change": "changed" if old and at not in self.ended else "new"})
            self.records[at] = {"id": at, "rev": old["rev"] + 1 if old else 1, "body": json.dumps(body), "by": self.caller}
            self.links |= links
            self.ended.pop(at, None)
        for key, at in held.items():
            if key not in now:
                changes.append({"package": package, "key": key, "change": "gone"})
                self.ended[at] = "gone"
        if now:
            self.in_force[package] = {"version": release["version"], "uses": release.get("uses", {}), "records": now, "source": release.get("source")}
        else:
            self.in_force.pop(package, None)
        return changes

    def stands_in_the_way(self, release, all_of_them):
        """Asked before the release is written: older, needs, taken"""
        package, version, out = release["package"], release["version"], []

        def way(what, name, why):
            out.append({"package": package, "what": what, "name": name, "why": why})

        have = self.in_force.get(package)
        coming = {one["package"]: one["version"] for one in all_of_them if one["records"]}
        ending = {one["package"] for one in all_of_them if not one["records"]}
        if have and release["records"] and above(have["version"], version):
            way("older", version, "%s %s is in force, which is newer than %s" % (package, have["version"], version))
        if have and release["records"] and have["version"] == version and copy.deepcopy(self).put_in_force(release):
            way("older", version, "%s %s is in force with other records: give these a new version" % (package, version))
        if not release["records"]:
            for name, one in self.in_force.items():
                if package in one["uses"] and name not in ending:
                    way("needs", package, "%s uses %s: end them together" % (name, package))
        for used, wanted in release.get("uses", {}).items():
            there = coming.get(used) or (self.in_force.get(used) or {}).get("version")
            if not there or not satisfies(there, wanted):
                way("needs", used, "%s uses %s %s, this brain has %s" % (package, used, wanted, there or "none"))
        theirs = {at: name for name, one in self.in_force.items() if name != package for at in one["records"].values()}
        owned = {(json.loads(self.records[at]["body"]).get("kind"), json.loads(self.records[at]["body"]).get("name")): name for at, name in theirs.items()}
        for record in release["records"]:
            said = (record["body"].get("kind"), record["body"].get("name"))
            owner = theirs.get(self.id_of(record["key"], record.get("space"))) or (owned.get(said) if said[0] in UNIQUE else None)
            if owner:
                way("taken", said[1] or record["key"], "the %s %s is already %s's" % (UNIQUE.get(said[0], "record"), said[1] or record["key"], owner))
        return out

    def leads_nowhere(self, releases):
        """Asked at the end, when every release is written: a name that no record answers to"""
        out, there = [], set(self.records) | {self.broker_id, "00000000-0000-0000-0000-000000000001"}
        for release in releases:
            for record in release["records"]:
                at = self.id_of(record["key"], record.get("space"))
                ends = {end: one.get(way + "_key") for one, way in [(l, "dst") for l in record.get("links", ())] + [(g, "holder") for g in record.get("grants", ())]
                        for end in [one.get(way) or self.id_of(one[way + "_key"], one.get(way + "_space"))]}
                named = {self.with_ids(m.group(0)): m.group(0) for m in ids.NAME.finditer(json.dumps(record["body"]))} if not record.get("literal") else {}
                for end, name in {**named, **ends}.items():
                    if end not in there and not name.startswith("@seed:" + ANCHOR):
                        out.append({"package": release["package"], "what": "needs", "name": name,
                                    "why": "%s names %s, which nobody declares" % (record["key"], name)})
                assert at in there
        return out
