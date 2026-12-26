"""The records of a brain as the mover meets them: read in bulk, whole, and written as one batch, as the person who signed in.

It calls the brain's own tools at /mcp, the address that takes a person's sign-in.

A write carries the sha256 of what it holds as its request id. So a write whose answer was lost is sent again and is never done twice, and
one equal to an earlier write is answered from the receipt of that one, each result marked `replayed`.
"""
import hashlib
import json
import time

from pkg.send import HttpBrain, NoAnswer, Refused

AGAIN = (5, 15, 30)        # seconds before a request that had no answer is sent again
BUSY_WAIT = 3              # seconds before the one new try of a write that another write stood in the way of
BUSY = ("deadlock", "lock_wait")                # the brain's words for that: it took this write back whole
TOO_MUCH = "bound"         # its word for a write that ran past the time one may take
AT_ONCE = 50               # records in one answer
PAGE = 1000                # links in one answer
MAX_BYTES = 8 << 20        # of one answer
IDS_ONLY = 1               # bytes of each body, when a find is asked for the ids alone


class Records:
    """What was read is kept until refresh()."""

    def __init__(self, brain=None):
        self.brain, self.held = brain or HttpBrain(), {}

    def of_kind(self, kind):
        """Every live record of a kind this person may see"""
        return self.whole(self.ids_of(kind))

    def ever_of_kind(self, kind):
        """The ended ones too, each with `ended`"""
        return self.whole(self.ids_of(kind, ended=True))

    def get(self, record_id):
        """{id, rev, body, links, and ended when it is}; None when there is none, or none that this person may see"""
        if record_id not in self.held:
            self.refresh([record_id])
        return self.held[record_id]

    def refresh(self, ids):
        """Reads these again, as they are now"""
        ids = list(dict.fromkeys(ids))
        for at in range(0, len(ids), AT_ONCE):
            self.read(ids[at:at + AT_ONCE])

    def write(self, ops):
        """The batch's results. Refused: the brain said no, and nothing was written. NoAnswer: it is not known"""
        request = {"ops": ops, "request_id": "sha256-" + hashlib.sha256(json.dumps(ops, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()}
        status, answer = self.ask("batch", request)
        if status == 503 and answer.get("reason") in BUSY:
            time.sleep(BUSY_WAIT)
            status, answer = self.ask("batch", request)
        if status != 200:
            raise refused(status, answer)
        if not isinstance(answer.get("results"), list):
            raise NoAnswer("the answer lacks its results")
        return answer["results"]

    # ---- inside
    def ids_of(self, kind, **more):
        ids, asked = [], {"kind": kind, "lim": 200, "body_bytes": IDS_ONLY, **more}
        while True:
            page = self.answer("find", asked)
            ids += [one["id"] for one in page["results"]]
            if not page.get("cursor") or not page["results"]:
                return list(dict.fromkeys(ids))
            asked["cursor"] = page["cursor"]

    def whole(self, ids):
        self.refresh([i for i in ids if i not in self.held])
        return [self.held[i] for i in ids if self.held[i] is not None]

    def read(self, ids):
        """One answer has room for so much: what it left unread is asked for again, and a record it cut is read by itself"""
        while ids:
            page, alone = self.nodes(ids), []
            for node in page["nodes"]:
                if len(ids) > 1 and is_cut(node):
                    alone.append(node["id"])
                else:
                    self.held[node["id"]] = self.to_the_end(node)
            self.held.update(dict.fromkeys(page["missing"]))
            for record_id in alone:
                self.read([record_id])
            left = page.get("unread") or []
            if len(left) >= len(ids):
                raise NoAnswer("the brain read none of %d records" % len(ids))
            ids = left

    def to_the_end(self, node):
        """The record with every page of its links. One that is still cut is never used in part"""
        if is_cut(node):
            raise NoAnswer("record %s came back in part" % node["id"])
        while node.get("links_next") is not None:
            page = self.answer("get_node", {"id": node["id"], "include": "links", "links_limit": PAGE, "links_after": node["links_next"], "max_bytes": MAX_BYTES})
            if "links" not in page:
                raise NoAnswer("the links of %s came back in part" % node["id"])
            node["links"] += page["links"]
            node["links_next"] = page.get("links_next")
        return node

    def nodes(self, ids):
        return self.answer("get_nodes", {"ids": ",".join(ids), "include": "body,links", "links_limit": PAGE, "max_bytes": MAX_BYTES})

    def answer(self, tool, given):
        status, answer = self.ask(tool, given)
        if status != 200:
            raise refused(status, answer)
        return answer

    def ask(self, tool, given):
        """(status, the answer). What had none is asked again: a read changes nothing, and a write has its request id"""
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": given}}
        for wait in (*AGAIN, None):
            try:
                status, answer = self.brain.ask("POST", "/mcp", message)
                break
            except NoAnswer:
                if wait is None:
                    raise
                time.sleep(wait)
        if status == 401:
            raise SystemExit("the brain refused the sign-in (401): run signin again")
        answer = answer if isinstance(answer, dict) else {}
        if status != 200:
            return status, answer
        result = answer.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("structuredContent"), dict):
            raise NoAnswer("the brain answered with no result: %s" % (answer.get("error"),))
        said = result["structuredContent"]
        return (said.get("status", 500) if result.get("isError") else 200), said


def refused(status, answer):
    """Refused only where the brain itself said no: 4xx, that this is too much at once, or that another write stood in its way and it
    took this one back whole"""
    why, reason = answer.get("error") or "the brain answered %d" % status, answer.get("reason")
    return Refused(reason or str(status), why) if 400 <= status < 500 or status == 503 and reason in (TOO_MUCH, *BUSY) else NoAnswer(why)


def is_cut(node):
    """Whether something is missing that no next page of links brings"""
    return "body" not in node or any(one.get("name") != "links" or node.get("links_next") is None for one in node.get("left_out") or ())
