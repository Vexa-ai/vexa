"""What one task may read and write: every write is checked in its own transaction and read back after commit."""
from core.api.agent.answers import record_ids
from core.api.agent.answers import body
from core.api.agent.core_door import first
from core.api.agent.model_door import AgentRefused
from core.api.agent.model_loop import ANSWER_MAX, TryAgain, as_shown, too_long


class Assignment:
    """One signed run. Resolve writes in the caller's transaction and verify after commit via MCP."""
    def __init__(self, agent, job, about, policy, beat):
        self.agent, self.core, self.me = agent, agent.core, agent.person
        self.job, self.about, self.policy, self.beat = job, about, policy, beat
        self.sources = set()
        self.read = set()
        self.saved = self.received = self.failed = False
        self.summary = self.subject = None
        self.receipt, self.effects = False, []   # the tool call that runs now: whether it is the receipt, and what it wrote
        self.practice = self.core.seedkeys.sid(policy["practice"])
        self.instruction = self.core.seedkeys.sid(policy["instruction"])
        self.version = None
        self.private = False

    def remember(self, key):
        self.sources.add(key)

    def verify_unchanged(self):
        node = self.agent.get(self.about)
        if (node.get("ended") or node.get("body_next") or node.get("left_out")
                or (node["id"], node["rev"], body(node)) != self.subject):
            raise AgentRefused("changed")

    def ready(self):
        return self.version and {self.job, self.about, self.instruction} <= self.read

    def validate(self, cursor, caller, ops, refs, results, filings=frozenset()):
        """Called by the core inside the write's transaction: refuse, and nothing is committed."""
        if str(caller) != self.me or len(results) != len(ops):
            raise AgentRefused("changed")
        if not self.ready():
            raise TryAgain("too_early", "Nothing was saved. First read the assigned job, its subject and the instruction, each with "
                           f"get_node and include body, and the rules with {self.policy['rules']}.")
        targets = self.effect_targets(ops, refs, results, filings)
        if not self.receipt:
            created = {str(item["id"]) for op, item in zip(ops, results, strict=True)
                       if op["op"] == "node" and not item.get("existing")}
            if not targets <= self.sources | created:
                raise TryAgain("not_read", "Nothing was saved. Read each record you change or link with get_node first.")
        if self.job in targets and not self.receipt:
            raise AgentRefused("changed")
        if self.receipt:
            if (len(ops) != 2 or ops[0]["op"] != "edit" or str(results[0]["id"]) != self.job
                    or "stage" in ops[0].get("set", {}) or ops[1]["op"] != "link"
                    or str(results[1]["src"]) != self.job or str(results[1]["dst"]) != self.practice):
                raise AgentRefused("changed")
            targets = {self.job}
        if not self.core.audience_allows(cursor, self.sources, targets, self.private):
            raise AgentRefused("visibility")

    def effect_targets(self, ops, refs, results, filings):
        """Keep each operation with its result in `effects`; the ids of the records they change."""
        targets = set()
        for index, (op, result) in enumerate(zip(ops, results, strict=True)):
            kind = op["op"]
            item = dict(result)
            if kind in ("link", "unlink"):
                item.update(src=str(self.core.R(refs, op["src"])), dst=str(self.core.R(refs, op["dst"])),
                            kind=self.core.KIND_NAMES.get(op["kind"], op["kind"]))
                targets.add(item["src"])
                # The new record already inherits this collection's readers.
                if index not in filings:
                    targets.add(item["dst"])
            else:
                key = str(item.get("node") or item["id"])
                targets.add(key)
            self.effects.append((kind, item, op))
        return targets

    def verify(self):
        """After the commit, read every change back as the person sees it."""
        latest = {}
        for kind, item, op in self.effects:
            if kind in ("edit", "node"):
                latest[str(item["id"])] = item["rev"]
            else:
                self.verify_effect(kind, item, op)
        for key, rev in latest.items():
            node = self.agent.get(key)
            if node["id"] != key or node["rev"] < rev or not node.get("body") or node.get("body_next") or node.get("left_out"):
                raise AgentRefused("unseen_record")
        if not self.receipt and any(not item.get("existing") and not item.get("replayed") and
               (kind not in ("end","unend") or item.get(kind)) for kind,item,_ in self.effects):
            self.saved = True

    def verify_effect(self, kind, item, op):
        if kind == "fact":
            page = self.agent.call("get_node", id=str(item["node"]), include="facts",
                                   facts_before=item["id"]+1, facts_limit=1)
            fact, = page["facts"]
            if (page["id"] != str(item["node"]) or fact["id"] != item["id"]
                    or fact["source"] != op["source"] or body(fact) != op["body"]):
                raise AgentRefused("unseen_fact")
        elif kind in ("link", "unlink"):
            page = self.agent.call("get_node", id=item["src"], include="links", link_kind=item["kind"])
            found = any(x["dir"] == "out" and x["id"] == item["dst"] for x in page["links"])
            if (page.get("left_out") or page["id"] != item["src"] or found != (kind == "link")
                    or (not found and page.get("links_next"))):
                raise AgentRefused("unseen_link")
        elif kind in ("end", "unend"):
            if bool(self.agent.get(str(item["id"])).get("ended")) != (kind == "end"):
                raise AgentRefused("unseen_end")
        elif kind == "alias":
            if self.agent.call("get_node", key=item["alias"], include="body")["id"] != str(item["node"]):
                raise AgentRefused("unseen_name")
        else:
            raise AgentRefused("unseen_kind")

    def rpc(self, name=None, args=None):
        """One MCP request of the model as the person: tools/list with no name, else one tool call.

        An answer too long for the model is not shown to it, so nothing in it counts as read. The job, its subject and the instruction
        have one shorter form that counts, the body alone, and the rules have none: the task stops when that form is too long.
        """
        if name is None:
            return self.core.mcp.handle(self.me, {"jsonrpc":"2.0", "id":1, "method":"tools/list"},
                                        session=self.core.AGENT.session)["result"]["tools"]
        before = (set(self.read), self.version, set(self.sources), self.subject, self.private)
        self.effects = []
        value = self.run(name, args)
        size = len(as_shown(value))
        if size <= ANSWER_MAX:
            return value
        if self.effects:
            return {"status":f"{name} saved its change. Its answer, {size} characters, is too long to show. Read back what you need."}
        needed = (self.read - before[0]) & {self.job, self.about, self.instruction} or self.version != before[1]
        self.read, self.version, self.sources, self.subject, self.private = before
        if name == "get_node" and args.get("include") != "body":
            raise TryAgain("answer_long", too_long(name, size) + " Read it again with include body: its text alone, without its history and links.")
        if needed:
            raise AgentRefused("context_long")
        raise TryAgain("answer_long", too_long(name, size))

    def run(self, name, args):
        """One tool call, checked and read back."""
        session = self.core.AGENT.session
        held = self.held_back(name, args)
        if held:
            return held
        self.receipt = name == self.policy["receipt"]
        summary = self.receipt_summary(args) if self.receipt else None
        if self.receipt and not self.core.mcp.declared(self.me)[name][0].get("vouched"):
            raise AgentRefused("changed")
        message = {"jsonrpc":"2.0", "id":1, "method":"tools/call", "params":{"name":name, "arguments":args}}
        self.core.AGENT.validate_effects = self.validate
        try:
            reply = self.core.mcp.handle(self.me, message, session=session)["result"]
        except TryAgain:
            self.effects = []
            self.note_failure(name)
            raise
        finally:
            del self.core.AGENT.validate_effects
        if reply["isError"] or args.get("dry_run"):
            self.note_failure(name)
            if not reply["isError"]:
                return {"error":"A dry run saves nothing. Make the call without dry_run.", "reason":"dry_run"}
            return self.refused((reply.get("structuredContent") or {}).get("reason"))
        value = reply["structuredContent"]
        if self.effects:
            return self.settle(args, value, summary)
        if name == "get_node" and not set(args) - {"id","of","key","include"}:
            shown = self.read_node(value, args.get("include"))
            if shown:
                return shown
        if name == self.policy["rules"] and args.get("practice") == self.practice:
            return self.read_rules(value)
        ids = set(record_ids(value))
        if not ids and name != "get_node":
            self.private = True
        for key in ids:
            if key not in self.sources:
                self.remember(key)
        return value

    def note_failure(self, name):
        """A change that was tried and not made: the task may not end as «No change» after it. A read that failed is no such try.

        A tool that is not in the list any more, or a list that does not come, counts as a change.
        """
        if name == self.policy["receipt"]:
            return
        before, self.failed = self.failed, True
        tool = next((t for t in self.rpc() if t["name"] == name), None)
        if tool and "dry_run" not in (tool.get("inputSchema") or {}).get("properties", {}):
            self.failed = before

    def refused(self, reason):
        """What the model is told of a call the core refused: never the core's own words, which may name what the person may not see."""
        if reason == "stale_revision":
            return {"error":"No committed result: the record changed after it was read. Read it again with get_node "
                            "and change only what the task needs.", "reason":"stale_revision"}
        if reason == "not_allowed":
            return {"error":"No committed result: this call is not allowed for this caller as things stand.",
                    "reason":"not_allowed"}
        return {"error":"No committed result. Check the arguments and try again."}

    def held_back(self, name, args):
        """What the model is told instead of a call that this run does not make now; None lets the call go on."""
        if self.job not in self.read and (name != "get_node" or args.get("id") != self.job):
            return {"error":"Read the assigned job first with get_node, include body."}
        if self.received:
            return {"status":"Receipt saved. End this turn. The host will finish the job."}
        if name in {self.policy[k] for k in ("claim","report","finish","fail")}:
            return {"error":"The host manages this run."}
        return None

    def receipt_summary(self, args):
        """The receipt's one line, once the run has read what it must and saved something or says why not."""
        summary = " ".join(str(args.get("summary", "")).split())
        no_change = summary.startswith("No change: ") and bool(summary[11:].strip())
        if (not self.ready() or not summary or len(summary) > 400
                or args.get("job") != self.job or args.get("practice") != self.practice
                or args.get("version") != self.version or self.saved == no_change
                or (no_change and self.failed)):
            raise TryAgain("receipt_wrong", "The receipt was not saved. It needs this job, its practice, the version the rules gave and a "
                           "summary of at most 400 characters. " + self.receipt_words())
        if no_change:
            self.verify_unchanged()
        return summary

    def receipt_words(self):
        """What the receipt's summary must say, as this run stands."""
        if self.saved:
            return "This task saved a change: the summary says what changed and does not start with \"No change: \"."
        if self.failed:
            return ("A change was tried and not made, so this task may not end as unchanged. Check the tool's schema with tools/list, make the "
                    "change, then save the receipt.")
        return "Nothing was saved: make the change, or start the summary with \"No change: \" and the reason."

    def settle(self, args, value, summary):
        """A committed write: read it back and, for the receipt, check that the job holds it."""
        self.received = False
        if self.receipt:
            self.beat("", first(value)["rev"])
        try:
            self.verify()
        except self.core.Fail as error:
            raise AgentRefused("unseen_change") from error
        if self.receipt:
            job = self.agent.get(self.job)
            if (job["rev"] != first(value)["rev"] or body(job).get("summary") != args["summary"]
                    or body(job).get("receipt") != args["receipt"]):
                raise AgentRefused("receipt_unseen")
            if not self.saved:
                self.verify_unchanged()
            self.summary = summary
            self.received = True
        return value

    def read_node(self, value, include=None):
        """Note a record read whole. The job itself is shown as its task, without its signed envelope."""
        node = first(value)
        key = node["id"]
        if include == "body" and key in (self.job, self.about, self.instruction) and (node.get("body_next") or node.get("left_out")):
            raise AgentRefused("context_long")       # its body alone did not come whole: there is no shorter form
        if node.get("body") and not node.get("body_next") and not node.get("left_out") and not node.get("ended"):
            if key == self.job:
                self.remember(key)
                self.read.add(key)
                return dict(id=key, body={k:body(node)[k] for k in ("title","about","how","stage")},
                            practice=self.practice, instruction=self.instruction, rules_tool=self.policy["rules"])
            if key == self.about and self.subject is None:
                self.subject = (key, node["rev"], body(node))
            if key == self.instruction and not node.get("vouched"):
                raise AgentRefused("changed")
            self.read.add(key)
            self.remember(key)
        return None

    def read_rules(self, value):
        """The practice and its rules in use, only when they were read whole."""
        practice, walk = value["results"]
        if (practice["id"] != self.practice or not practice.get("vouched") or practice.get("body_next")
                or practice.get("left_out") or walk.get("cursor") or walk.get("left_out")
                or walk["node"] != self.practice):
            raise AgentRefused("changed")
        self.remember(self.practice)
        rules = []
        for hit in walk["results"]:
            if hit["id"] == self.job:
                continue
            node = self.agent.get(hit["id"])
            if node.get("left_out") or node.get("body_next"):
                raise AgentRefused("rules_cut")
            rule = body(node)
            if rule.get("kind") == self.policy["rule_kind"] and rule.get("state") == "in_use":
                self.remember(hit["id"])
                rules.append(rule["text"])
        self.version = body(practice)["version"]
        return dict(version=self.version, base=body(practice)["base"], rules=rules, practice=self.practice)
