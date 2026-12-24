"""FakeBrain · the core, as the install sees it, kept in memory: for pkg's tests and for any package's own tests."""
import json
import uuid


class FakeBrain:
    """The core, as the install sees it: records by id, links as (src, dst, kind), facts per record, ends by id."""
    caller = "op"
    broker_id = "b0000000-0000-4000-8000-000000000001"          # an invented one; None: a brain that names no broker

    def __init__(self):
        self.records, self.links, self.facts, self.ended = {}, set(), {}, {}

    def sid(self, key):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "op/" + key))

    def broker(self):
        return self.broker_id

    def read(self, key):
        record = self.records.get(self.sid(key))
        return dict(record) if record else None

    def get(self, record_id):
        """a record as get_node gives it: its links both ways, its grants, and its facts newest first; None when missing"""
        record = self.records.get(record_id)
        if record is None:
            return None
        grants = [{"src": src, "kind": kind} for (src, dst, kind) in self.links if dst == record_id and kind in ("see", "change")]
        linked = lambda kind: isinstance(kind, int) or kind in ("in", "owned_by")     # get_node names the core's links, numbers the rest
        links = [{"id": dst, "kind": kind, "dir": "out"} for (src, dst, kind) in self.links if src == record_id and linked(kind)]
        links += [{"id": src, "kind": kind, "dir": "in"} for (src, dst, kind) in self.links if dst == record_id and linked(kind)]
        ended = {"ended": self.ended[record_id]} if record_id in self.ended else {}      # get_node's `ended`, as core_ended_at
        return dict(record, grants=grants, links=links, facts=list(reversed(self.facts.get(record_id, []))), **ended)

    def there(self, record_id):
        if record_id not in self.records:
            from pkg.wire import Refused
            raise Refused(json.dumps({"status": 404, "error": "not found"}))

    def members(self, collection_id):
        """the records filed in a collection: the sources of its `in` links; of a record that is not there, the core's 404"""
        self.there(collection_id)
        return [src for (src, dst, kind) in self.links if dst == collection_id and kind == "in"]

    def groups_of(self, record_id):
        """the Groups a record is a member of: the targets of its `member` links; of a record that is not there, the core's 404"""
        self.there(record_id)
        return [dst for (src, dst, kind) in self.links if src == record_id and kind in ("member", 1)]

    def ever_of_kind(self, kind):
        """every record of a kind, ended ones included (find's ended=1)"""
        return self.of_kind(kind)

    def members_of_group(self, group_id):
        """a Group's members: the sources of its `member` links"""
        self.there(group_id)
        return [src for (src, dst, kind) in self.links if dst == group_id and kind in ("member", 1)]

    def of_kind(self, kind):
        return [self.get(i) for i, r in sorted(self.records.items()) if json.loads(r["body"]).get("kind") == kind]

    def kind_counts(self):
        counts = {}
        for record in self.records.values():
            kind = json.loads(record["body"]).get("kind")
            counts[kind] = counts.get(kind, 0) + 1
        return counts

    def add(self, key, body, changed_by=None):
        record_id = self.sid(key)
        self.records[record_id] = {"id": record_id, "rev": 1, "body": json.dumps(body)}
        if changed_by:
            self.links.add((changed_by, record_id, "change"))
        return record_id

    def apply(self, ops):
        """the ops in order; a refused one (Refused409) raises before it writes"""
        for op in ops:
            if op["op"] == "node":
                if "space" in op:                               # a node in a Group's key space (core_node_space_key)
                    from pkg.wire import space_key_id
                    record_id = space_key_id(op["space"], op["key"])
                else:
                    record_id = self.sid(op["key"])
                assert record_id not in self.records, "record exists: " + op["key"]
                self.records[record_id] = {"id": record_id, "rev": 1, "body": op["body"], "by": self.caller}   # get_node's by
            elif op["op"] == "edit":
                record = self.records[op["id"]]
                assert record["rev"] == op["rev"], "stale rev"
                body = json.loads(op["body"]) if "body" in op else dict(json.loads(record["body"]), **op.get("set", {}))
                for entry in op.get("patch", []):              # as core/api/server.py apply_entry: top-level paths only here
                    field = entry["path"][0]
                    if "old" in entry:
                        n = str(body.get(field, "")).count(entry["old"])
                        if n != 1:
                            raise Refused409("old occurs %d times at %s" % (n, field))
                        body[field] = body[field].replace(entry["old"], entry["new"], 1)
                    elif "is" in entry:                         # exact equality, JSON types kept apart (server.py apply_entry)
                        if field not in body or json.dumps(body[field], sort_keys=True) != json.dumps(entry["is"], sort_keys=True):
                            raise Refused409("the value at %s is not the one expected" % field)
                    elif "set" in entry:
                        body[field] = entry["set"]
                for field in op.get("unset", []):
                    body.pop(field, None)
                record["body"], record["rev"] = json.dumps(body), record["rev"] + 1
            elif op["op"] == "link":
                self.links.add((op["src"], op["dst"], op["kind"]))
            elif op["op"] == "unlink":
                self.links.discard((op["src"], op["dst"], op["kind"]))
            elif op["op"] == "fact":
                self.facts.setdefault(op["node"], []).append({"body": op["body"], "source": op["source"], "by": self.caller})
            elif op["op"] == "end":                             # core_end: already ended, nothing written
                self.ended.setdefault(op["id"], op.get("reason", "person"))
            elif op["op"] == "unend":
                self.ended.pop(op["id"], None)

    def call_tool(self, calls, caller, open_id=None, accounts=None):
        """a write tool's calls, as the core runs them for the caller (core/api/server.py write, shared/contracts/toolstep.v1): `as`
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
            else:
                raise AssertionError("call_tool runs node, link and end: " + op["op"])
        return out


class ToolRefused(Exception):
    """what the core answers a refused tool call with: its status (403, 409), the whole call rolled back"""
    def __init__(self, status, why):
        super().__init__("%d %s" % (status, why)); self.status = status


class Refused409(Exception):
    """what the core answers 409 for: here, a patch entry whose old text is not there exactly once, or whose is is not the value"""
