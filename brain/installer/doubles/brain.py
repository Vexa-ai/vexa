"""The stand-in brain: it holds records and runs a tool as the core does, in memory, with nothing around it. releases.py adds the
side an install meets.

It answers what follows from the request and from what it holds. It does not know who may see a record. NOT_CHECKED lists what it
leaves open; alone.py prints the list, so nobody takes its yes for the core's.
"""

class NotAnswered(Exception):
    """A call the test gives no answer for. Refused, so a package cannot come to rely on a call nobody wrote down."""


class Outside:
    def __init__(self, answers):
        """answers: {call name: answer}, as in a package's tests/alone.json"""
        self.answers, self.asked = answers, []

    def call(self, call, args):
        """The answer written for this call; every call is kept in `asked` for the test to read"""
        self.asked.append((call, args))
        if call not in self.answers:
            raise NotAnswered("no answer is written for the outside call %s" % call)
        return self.answers[call]


import json
import uuid

NOT_CHECKED = ("whose access moves", "who may see or change a record", "whether an automation's identity may do its steps")


def filled(value, given):
    """a tool's step with its inputs in place, as the core fills it"""
    if isinstance(value, dict):
        return given[value["$in"]] if set(value) == {"$in"} else {k: filled(v, given) for k, v in value.items()}
    return [filled(v, given) for v in value] if isinstance(value, list) else value


class FakeBrain:
    """Records by id, links as (src, dst, kind), facts per record, ends by id."""
    caller = "op"
    broker_id = "b0000000-0000-4000-8000-000000000001"          # an invented one; None: a brain that names no broker

    def __init__(self):
        self.records, self.links, self.facts, self.ended = {}, set(), {}, {}

    def sid(self, key):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "op/" + key))

    def read(self, key):
        record = self.records.get(self.sid(key))
        return dict(record) if record else None

    def get(self, record_id, with_ended=False):
        """a record as get_node gives it: its links both ways, its grants, and its facts newest first; None when missing. A link whose other
        end has ended is left out, or marked `ended` when the ended ones are asked for too"""
        record = self.records.get(record_id)
        if record is None:
            return None
        grants = [{"src": src, "kind": kind} for (src, dst, kind) in self.links if dst == record_id and kind in ("see", "change")]
        linked = lambda kind: isinstance(kind, int) or kind in ("in", "owned_by")     # get_node names the core's links, numbers the rest
        links = [{"id": dst, "kind": kind, "dir": "out"} for (src, dst, kind) in self.links if src == record_id and linked(kind)]
        links += [{"id": src, "kind": kind, "dir": "in"} for (src, dst, kind) in self.links if dst == record_id and linked(kind)]
        links = [dict(link, ended=True) if link["id"] in self.ended else link for link in links if with_ended or link["id"] not in self.ended]
        ended = {"ended": self.ended[record_id]} if record_id in self.ended else {}      # get_node's `ended`, as core_ended_at
        return dict(record, grants=grants, links=links, facts=list(reversed(self.facts.get(record_id, []))), **ended)

    def put(self, records, links=(), person="op"):
        """records a person already has: {name: body}, and [from, link code, to] by those names; a name is the record's id here"""
        for name, body in records.items():
            self.records[name] = {"id": name, "rev": 1, "body": json.dumps(body), "by": person}
        self.links |= {tuple(link) for link in links}

    def run_tool(self, tool, given, person, opened=None, outside=None):
        """one declared tool with its inputs in place, as this person, on the record they have open -> what its steps answer.
        A key is that person's own: the same key twice is one record, and two people have one each"""
        where = {"id": opened, "rev": self.records[opened]["rev"]} if opened else {}

        def held(value):
            if isinstance(value, dict):
                return where[value["$open"]] if set(value) == {"$open"} else {k: held(v) for k, v in value.items()}
            return [held(v) for v in value] if isinstance(value, list) else value

        out, writes = [], []
        for step in held(filled(tool["calls"], given)):
            if step["op"] == "connection":
                out.append(outside.call(step["call"], step["args"]))
            elif step["op"] == "get":
                out.append(self.get(step["id"]))
            else:
                if isinstance(step.get("key"), dict):
                    step["key"] = json.dumps([tool["name"]] + [given[name] for name in step["key"]["args"]])
                writes.append(step)
        return out + (self.call_tool(writes, person) if writes else [])

    def add(self, key, body, changed_by=None):
        record_id = self.sid(key)
        self.records[record_id] = {"id": record_id, "rev": 1, "body": json.dumps(body)}
        if changed_by:
            self.links.add((changed_by, record_id, "change"))
        return record_id

    def write(self, ops):
        """the edits and facts of one tool, in order; a refused one (Refused409) raises before it writes"""
        for op in ops:
            if op["op"] == "fact":
                self.facts.setdefault(op["node"], []).append({"body": op["body"], "source": op["source"], "by": self.caller})
                continue
            record = self.records[op["id"]]
            if record["rev"] != op["rev"]:                 # as the core's write refuses it, also under python -O
                raise AssertionError("stale rev")
            body = json.loads(op["body"]) if "body" in op else dict(json.loads(record["body"]), **op.get("set", {}))
            for entry in op.get("patch", []):              # top-level paths only here
                if "check" in entry:                        # a guard {check, say}: here only a top-level field equal to a value
                    check = entry["check"]
                    assert check.get("op") == "eq" and len(check["args"]) == 2 and set(check["args"][0]) == {"$field"}, \
                        "the double checks only {op: eq, args: [{$field: name}, value]}: %r" % (check,)
                    if body.get(check["args"][0]["$field"]) != check["args"][1]:
                        raise Refused409(entry["say"])
                    continue
                field = entry["path"][0]
                if "old" in entry:
                    n = str(body.get(field, "")).count(entry["old"])
                    if n != 1:
                        raise Refused409("old occurs %d times at %s" % (n, field))
                    body[field] = body[field].replace(entry["old"], entry["new"], 1)
                elif "is" in entry:                         # exact equality, JSON types kept apart
                    if field not in body or json.dumps(body[field], sort_keys=True) != json.dumps(entry["is"], sort_keys=True):
                        raise Refused409("the value at %s is not the one expected" % field)
                elif "set" in entry:
                    body[field] = entry["set"]
            for field in op.get("unset", []):
                body.pop(field, None)
            record["body"], record["rev"] = json.dumps(body), record["rev"] + 1

    def call_tool(self, calls, caller, open_id=None, accounts=None):
        """a write tool's calls, as the core runs them for the caller (core/api/records/operations.py write, shared/contracts/language.v2): `as`
        names, a keyed node in the caller's own key space (no space: its id from the caller and the key, core_node_key). A keyed node
        already there applies nothing, the whole call rolled back, and answers it with existing; with existing "unend" (a re-press)
        it is found, unended if it was ended, and the call goes on. {"$account": k}: the caller's own collection at k (accounts:
        {(caller, k): id}), only as an in link's dst. A link already there is 409 and rolls the call back, unless its src is a node
        this call re-pressed and its dst is live: then it is found. {"$open": "id"}: open_id. An end needs the caller's
        change on the node (its writer, or a change link): else 403, rolled back. Refusals raise ToolRefused."""
        import copy
        kept = copy.deepcopy((self.records, self.links, self.facts, self.ended))
        refs, out, repressed = {}, [], set()

        def back(status, why):
            self.records, self.links, self.facts, self.ended = kept
            raise ToolRefused(status, why)

        def named(v):
            if v == {"$open": "id"}:
                return open_id
            return refs.get(v, v) if isinstance(v, str) else v

        for op in calls:
            if op["op"] == "node":
                assert "space" not in op, "a tool's keyed create names no space"
                record_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "%s/%s" % (caller, op["key"]))) if "key" in op else str(uuid.uuid4())
                if record_id in self.records:
                    if op.get("existing") != "unend":
                        self.records, self.links, self.facts, self.ended = kept
                        return [{"id": record_id, "rev": self.records[record_id]["rev"], "existing": True}]
                    was = self.ended.pop(record_id, None)
                    repressed.add(record_id)
                    out.append({"id": record_id, "rev": self.records[record_id]["rev"], "existing": True,
                                "unend": "unend:%s" % record_id if was else None})
                else:
                    self.records[record_id] = {"id": record_id, "rev": 1, "body": json.dumps(op["body"]), "by": caller}
                    out.append({"id": record_id, "rev": 1})
                if "as" in op:
                    refs[op["as"]] = record_id
            elif op["op"] == "link":
                src, dst = named(op["src"]), op["dst"]
                if isinstance(dst, dict) and set(dst) == {"$account"}:
                    dst = (accounts or {}).get((caller, dst["$account"]))
                    if dst is None:
                        back(403, "the caller has no node of its own at that key")
                dst = named(dst)
                kind = "in" if op["kind"] in ("in", 5) else op["kind"]
                if (src, dst, kind) in self.links:
                    if src in repressed and dst not in self.ended:
                        out.append({"src": src, "dst": dst, "kind": kind, "existing": True}); continue
                    back(409, "exists")
                self.links.add((src, dst, kind))
                out.append({"src": src, "dst": dst, "kind": kind})
            elif op["op"] == "end":
                nid = named(op["id"])
                r = self.records.get(nid)
                if not r or not (r.get("by") == caller or (caller, nid, "change") in self.links):
                    back(403, "the caller may not change that node")
                was = nid in self.ended
                self.ended.setdefault(nid, op.get("reason", "person"))
                out.append({"id": nid, "end": None if was else "end:%s" % nid})
            elif op["op"] in ("edit", "fact"):
                where = "id" if op["op"] == "edit" else "node"
                nid = named(op[where])
                r = self.records.get(nid)
                if not r or not (r.get("by") == caller or (caller, nid, "change") in self.links):
                    back(403, "the caller may not change that node")
                try:
                    self.write([dict(op, **{where: nid})])
                except Refused409 as error:
                    back(409, str(error))
                out.append({"id": nid, "rev": r["rev"]})
            else:
                raise AssertionError("call_tool runs node, link, edit, fact and end: " + op["op"])
        return out


class ToolRefused(Exception):
    """what the core answers a refused tool call with: its status (403, 409), the whole call rolled back"""
    def __init__(self, status, why):
        super().__init__("%d %s" % (status, why)); self.status = status


class Refused409(Exception):
    """what the core answers 409 for: here, a patch entry whose old text is not there exactly once, or whose is is not the value"""
