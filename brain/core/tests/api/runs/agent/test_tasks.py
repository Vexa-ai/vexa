"""Model turns use the same user, session, prompt, and resolved MCP operations."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.api.runs.agent.assignment import Assignment
from core.api.runs.agent.model_door import ListenerRefused, ResearchError
from core.api.runs.agent.tasks import CloudTask, STOPPED, stop_code


class TaskTest(unittest.TestCase):
    def setUp(self):
        self.b = dict(scope="caller-mcp-v2",prompt="same handoff", about="target", creator="request_task", model="model",
                      connection="personal", consent_revision=1, public_name="Example")
        self.tools = {n: (dict(id=n, vouched=True),) for n in
                      ["dispatch_mcp_task","request_task","rules","update_item","receipt"]}
        self.seen = []
        self.core = SimpleNamespace(AGENT=SimpleNamespace(session="session"), worker=object(),
            Fail=PermissionError, not_ended=lambda owner:None, core_setting=lambda k:True,
            session_submission=lambda owner,name,args,at: json.dumps(args,sort_keys=True),
            seedkeys=SimpleNamespace(OPERATOR="root", sid=lambda k:k,
                key_id=lambda person,key: "task" if key==["target"] else "other"),
            toolsession=SimpleNamespace(check_session=lambda owner,s:s, lease_of=lambda *a:{"job":"task"},
                input_key_text=lambda tool,values:values["args"], is_read_tool=lambda ops:ops[0]["op"]=="get"),
            mcp=SimpleNamespace(handle=self.handle,declared=lambda p:self.tools,
                unwrap=lambda n,a:(a["name"],a["args"]) if n=="call_tool" else (n,a)))
        self.agent = CloudTask(self.core, "me")
        self.agent.find = lambda kind:[dict(by="me",body=dict(role="chosen",connection="personal",model="model"))]
        self.policy = dict(creator="request_task",queue="Queue",profiles=["chosen"],receipt="receipt",
                           practice="practice", instruction="instruction", rules="rules", rule_kind="rule",
                           claim="claim",report="report",finish="finish",fail="fail")
        self.action = dict(by="root",vouched=True,body=self.policy,id="action")
        self.rev = 1
        self.core.ALL = "all"
        self.core.R = lambda refs,key:key
        self.core.KIND_NAMES = {}
        self.core.audience_allows = lambda c,s,t,p:self.wide not in t
        self.summary = "verified link"
        self.base = "go"
        self.drift = False
        self.agent.call = self.read
        self.agent.get = lambda jid: self.read("get_node", id=jid)
        self.bad_link = False
        self.wide = None
        self.long_write = False
        self.long_history, self.long_body, self.cut_body = (), (), ()

    def permissions(self, key):
        grants = [{"holder":"group","until":None,"holder_ended":False}]
        if key == self.wide:
            grants.append(dict(grants[0],holder="other"))
        return dict(id=key, grants=grants, grants_hidden=[], filed_in=[])

    def read(self, name, id, **kw):
        self.assertEqual(name, "get_node")
        return dict(self.permissions(id), rev=self.rev if id=="task" or self.drift else 1, vouched=True,
                    body=dict(title="task",how="instructions",stage="claimed",about="target",summary=self.summary,receipt="v1"),
                    links=[] if self.bad_link else [{"dir":"out","id":"practice" if id=="task" else "b"}])


    def handle(self, owner, msg, session):
        self.assertEqual((owner, session), ("me","session"))
        if msg["method"] == "tools/list":
            writes = {"properties":{"dry_run":{}, "request_id":{}}}
            return {"result":{"tools":[dict(name=n, **({"inputSchema":writes} if n in ("receipt","link_items") else {}))
                                       for n in ["rules","receipt","link_items","get_node","fails","long","odd","refused"]]}}
        self.assertEqual(msg["method"], "tools/call")
        self.seen.append(msg["params"])
        name,args = msg["params"]["name"],msg["params"]["arguments"]
        if name == "fails":
            raise self.core.Fail("text of a private record")
        if name == "long":
            value = dict(text="private" * 3000)
        elif name == "get_node":
            value = self.read(name, **args)
            if args["id"] in self.long_history and args.get("include") != "body":
                value["facts"] = ["private revision" * 1200]
            if args["id"] in self.long_body:
                value["body"]["text"] = "x" * 16001
            if args["id"] in self.cut_body:
                value["body_next"] = 9000
        elif name == "refused":
            return {"result":{"structuredContent":dict(status=400, error="text of a private record"),"isError":True}}
        elif name == "odd":
            value = dict(error="nothing here", reason="text of a private record")
        elif name == "rules":
            value = dict(tool=name,results=[dict(id="practice",vouched=True,body=dict(version="1",base=self.base)),
                                            dict(node="practice",results=[])])
        else:
            ops = [dict(op="link",src="a",dst="b",kind=103)]
            results = [dict(src="a",dst="b",kind=103)]
            if name == "receipt":
                ops = [dict(op="edit",id="task"),dict(op="link",src="task",dst="practice",kind=103)]
                results = [dict(id="task",rev=2),dict(src="task",dst="practice",kind=103)]
            if not args.get("dry_run"):
                self.core.AGENT.validate_effects(None,owner,ops,{},results)
            if name=="receipt":
                self.rev=2
            value = dict(tool=name,results=results,submission="private proof",dispatch="private envelope")
            if self.long_write and name != "receipt":
                value["text"] = "x" * 20000
        return {"result":{"structuredContent":value,"isError":False}}

    def test_assignment(self):
        args = dict(job="task",rev=1,request="mcp-full-v2-1",dispatch=json.dumps(self.b))
        b = dict(stage="waiting",kind="Queue",about="target",executor="cloud_mcp",
                 request=args["request"],dispatch=args["dispatch"],submission="100."+json.dumps(args,sort_keys=True))
        job = dict(id="task",body=b,rev=2,by="me")
        self.assertEqual(self.agent.dispatch(job,self.action),(self.b,100))
        self.assertIsNone(self.agent.dispatch(job,dict(self.action,vouched=False)))
        for change in (dict(rev=3),dict(by="someone"),dict(body=dict(b,stage="claimed")),
                       dict(body=dict(b,dispatch="{}")),dict(body=dict(b,about="other"))):
            self.assertIsNone(self.agent.dispatch(dict(job,**change),self.action))

    def test_a_submission_without_its_proof(self):
        args = dict(job="task",rev=1,request="mcp-full-v2-1",dispatch=json.dumps(self.b))
        b = dict(stage="waiting",kind="Queue",about="target",executor="cloud_mcp",
                 request=args["request"],dispatch=args["dispatch"],submission="100")
        for body in (b, dict(b,submission="100.\u00e9"), {k:v for k,v in dict(b,submission="100.x").items() if k != "dispatch"}):
            with self.subTest(body=body):
                self.assertIsNone(self.agent.dispatch(dict(id="task",body=body,rev=2,by="me"),self.action))

    def test_legacy_signed_request(self):
        for prefix,scope in [("mcp-ref-",None),("mcp-full-v2-",None),("mcp-ref-","caller-mcp-v2")]:
            args = dict(job="task",rev=1,request=prefix+"1",dispatch=json.dumps(dict(self.b,scope=scope)))
            b = dict(stage="waiting",kind="Queue",about="target",executor="cloud_mcp",
                     request=args["request"],dispatch=args["dispatch"],submission="100."+json.dumps(args,sort_keys=True))
            self.assertIsNone(self.agent.dispatch(dict(id="task",body=b,rev=2,by="me"),self.action))

    def execute(self, ready=True, dry=False, empty=False, unchanged=False):
        calls = [] if empty else [("get_node",dict(id=k)) for k in ("task","target","instruction","a","b")]
        if not empty:
            calls += [("rules",dict(practice="practice")),
                      ("call_tool",dict(name="link_items",args={"from":"a","to":"b","dry_run":dry})),
                      ("receipt",dict(job="task",practice="practice",version="1",summary=self.summary,receipt="v1"))]
            if unchanged:
                calls.pop(-2)

        def respond(*identity, **kw):
            if "messages" not in kw:
                return {"ready":ready}
            self.assertEqual(kw["messages"][0]["content"],self.b["prompt"])
            self.assertNotIn("private envelope",str(kw["messages"]))
            self.assertNotIn("private proof",str(kw["messages"]))
            if not calls:
                return {"stop_reason":"end_turn","content":[{"text":"done"}]}
            name,args = calls.pop(0)
            return {"stop_reason":"tool_use","content":[dict(type="tool_use",id="x",name="brain_mcp",
                    input=dict(method="tools/call",name=name,arguments=args))]}
        with patch("core.api.runs.agent.tasks.signed",respond), patch("core.api.runs.agent.model_loop.signed",respond):
            return self.agent.execute(self.b,"task","run",100,self.action,lambda *args:None,lambda:self.rev)

    def test_personal_session_links_other_records(self):
        self.assertIn("verified", self.execute())
        self.assertIn("link_items",[m["name"] for m in self.seen])
        self.assertFalse(hasattr(self.core.AGENT,"validate_effects"))

    def test_incomplete(self):
        for kw in (dict(empty=True),dict(dry=True)):
            with self.assertRaises(ListenerRefused):
                self.execute(**kw)

    def test_readback(self):
        self.bad_link = True
        with self.assertRaises(ListenerRefused):
            self.execute()

    def test_wider_destination(self):
        self.wide = "b"
        with self.assertRaisesRegex(ListenerRefused,"visibility"):
            self.execute()
        self.assertFalse(hasattr(self.core.AGENT,"validate_effects"))

    def test_no_change_reason(self):
        self.summary = "No change: current sources match."
        self.assertEqual(self.execute(unchanged=True), self.summary)

    def test_no_change_after_dry_run(self):
        self.summary = "No change: current sources match."
        with self.assertRaises(ListenerRefused):
            self.execute(dry=True)

    def test_no_change_on_stale_subject(self):
        self.summary = "No change: current sources match."
        self.drift = True
        with self.assertRaises(ListenerRefused):
            self.execute(unchanged=True)

    def test_required_context_cut(self):
        self.base = "x" * 16001
        with self.assertRaises(ListenerRefused):
            self.execute()
        self.assertNotIn("link_items",[m["name"] for m in self.seen])

    def test_consent_revoked(self):
        with self.assertRaises(ListenerRefused):
            self.execute(ready=False)
        self.assertFalse(self.seen)

    def test_edit_read_back_after_a_later_write(self):
        for now, holds in ((2, True), (3, True), (1, False)):
            assignment = Assignment(self.agent, "task", "target", self.policy, lambda *a: None)
            assignment.receipt = False
            assignment.effects = [("edit", dict(id="a", rev=2), dict(op="edit", id="a"))]
            self.agent.get = lambda key, now=now: dict(id=key, rev=now, body=dict(title="a"))
            with self.subTest(rev=now):
                if holds:
                    assignment.verify()
                    self.assertTrue(assignment.saved)
                else:
                    with self.assertRaises(ListenerRefused):
                        assignment.verify()

    def test_a_lost_race_is_named(self):
        assignment = Assignment(self.agent, "task", "target", self.policy, lambda *a: None)
        assignment.read.add("task")
        for refusal in (dict(status=409, error="stale edit", reason="stale_revision", current_rev=9),
                        dict(status=409, error="stale edit", reason="stale_revision"),
                        dict(status=403, error="not allowed", reason="not_allowed")):
            self.core.mcp.handle = lambda owner, message, refusal=refusal, **kw: {"result": {"isError": True, "structuredContent": refusal}
                if message["method"] == "tools/call" else {"tools": [dict(name="update_item", inputSchema={"properties": {"dry_run": {}}})]}}
            with self.subTest(refusal=refusal):
                said = assignment.rpc("update_item", dict(id="a", rev=8))
                self.assertTrue(assignment.failed)
                if refusal["reason"] == "stale_revision":
                    self.assertEqual(set(said), {"error", "reason"})
                    self.assertEqual(said["reason"], "stale_revision")
                    self.assertIn("Read it again", said["error"])
                else:
                    self.assertEqual(said["reason"], "not_allowed")
                    self.assertIn("not allowed", said["error"])
                    self.assertNotIn("will not change", said["error"])

    READS = [("get_node",dict(id="task")), ("get_node",dict(id="target")), ("get_node",dict(id="instruction")),
             ("rules",dict(practice="practice")), ("get_node",dict(id="a")), ("get_node",dict(id="b"))]
    LINK = ("link_items",{"from":"a","to":"b"})

    def replay(self, turns, usage=None):
        """a model that gives these turns in order: a call, or the reason it ended its turn; after the last it ends every turn"""
        turns, self.told = list(turns), []
        def respond(*identity, **kw):
            if "messages" not in kw:
                return {"ready":True}
            messages = kw["messages"]
            self.assertEqual(len(messages), 1 + 2 * kw["round"])
            for call, result in zip(messages[1::2], messages[2::2], strict=True):   # all the broker takes: a call and its result
                self.assertEqual((call["content"][0]["type"], result["content"][0]["type"]), ("tool_use","tool_result"))
                self.assertEqual(call["content"][0]["id"], result["content"][0]["tool_use_id"])
            self.assertNotIn(kw["round"], self.rounds)      # the broker takes a round once
            self.rounds.append(kw["round"])
            self.told = [m["content"][0]["content"] for m in messages[2::2]]
            turn = turns.pop(0) if turns else "end_turn"
            if isinstance(turn, str):
                return {"stop_reason":turn, "content":[{"type":"text","text":"I am done."}], "usage":usage}
            return {"stop_reason":"tool_use", "usage":usage, "content":[dict(type="tool_use",id="x",name="brain_mcp",
                    input=dict(method="tools/call",name=turn[0],arguments=turn[1]))]}
        self.rounds = []
        with patch("core.api.runs.agent.tasks.signed",respond), patch("core.api.runs.agent.model_loop.signed",respond):
            return self.agent.execute(self.b,"task","run",100,self.action,lambda *args:None,lambda:self.rev)

    def receipt(self, **changed):
        return ("receipt",dict(dict(job="task",practice="practice",version="1",summary=self.summary,receipt="v1"),**changed))

    def test_a_turn_that_ends_early_goes_on(self):
        """three reads, then a closing text and no receipt: the task went on record as incomplete"""
        self.assertEqual(self.replay(self.READS[:3] + ["end_turn"] + self.READS[3:] + [self.LINK, self.receipt()]), self.summary)
        self.assertIn("Read the assigned job", self.told[3])
        self.assertEqual(self.replay_again(self.READS + [self.LINK, "end_turn", self.receipt()]), self.summary)
        self.assertIn("then call receipt", self.told[7])
        self.assertIn('"name": "receipt"', self.told[7])
        self.assertEqual(self.replay_again(["max_tokens"] + self.READS + [self.LINK, self.receipt()]), self.summary)
        self.assertIn("cut off", self.told[0])

    def replay_again(self, turns):
        self.rev = 1
        return self.replay(turns)

    def test_a_model_that_never_ends_the_task_is_stopped(self):
        for turns, code in ((self.READS, "no_receipt"), (self.READS[:2], "context_unread"),
                            (self.READS + ["max_tokens"] * 3, "answer_cut")):
            with self.subTest(code=code), self.assertRaisesRegex(ListenerRefused, "^" + code + "$"):
                self.replay_again(turns)
            self.assertLessEqual(len(self.rounds), len(turns) + 3)

    def test_a_call_that_came_to_nothing_goes_back(self):
        for wrong, code, words in (
                (("no_tool",{}), "no_such_tool", "no_tool is not a tool"),
                (("fails",{}), "tool_failed", "fails did not answer"),
                (("long",{}), "answer_long", "long answered with 2"),
                (self.receipt(version="2"), "receipt_wrong", "The receipt was not saved")):
            with self.subTest(code=code):
                self.assertEqual(self.replay_again(self.READS + [wrong, self.LINK, self.receipt()]), self.summary)
                told = json.loads(self.told[6])
                self.assertEqual(told["reason"], code)
                self.assertIn(words, told["error"])
                self.assertNotIn("private", self.told[6])

    def test_a_write_too_early_saves_nothing_and_goes_back(self):
        """the core drops the write; the model reads what it left out and may write then"""
        turns = self.READS[:3] + [self.LINK] + self.READS[3:4] + [self.LINK] + self.READS[4:] + [self.LINK, self.receipt()]
        self.assertEqual(self.replay(turns), self.summary)
        self.assertEqual([json.loads(self.told[i])["reason"] for i in (3, 5)], ["too_early", "not_read"])
        self.assertFalse(hasattr(self.core.AGENT,"validate_effects"))

    def test_mistakes_are_counted(self):
        with self.assertRaisesRegex(ListenerRefused, "^too_many_mistakes$"):
            self.replay(self.READS + [("no_tool",{})] * 100)
        self.assertEqual(len(self.rounds), len(self.READS) + 13)

    def test_a_refusal_for_rights_stays_one(self):
        self.wide = "b"
        with self.assertRaisesRegex(ListenerRefused,"^visibility$"):
            self.replay(self.READS + [self.LINK, self.LINK])
        self.assertEqual(len(self.rounds), len(self.READS) + 1)

    def test_a_long_answer_to_a_write_is_told_as_saved(self):
        self.long_write = True
        self.assertEqual(self.replay(self.READS + [self.LINK, self.receipt()]), self.summary)
        self.assertIn("saved its change", self.told[6])

    def test_a_long_context_stops_with_its_own_code(self):
        self.base = "x" * 16001
        with self.assertRaisesRegex(ListenerRefused,"^context_long$"):
            self.replay(self.READS)

    def test_a_long_history_is_read_by_the_body_alone(self):
        """the subject's facts were too long to show: the task stopped although its body is short"""
        self.long_history = ("target", "instruction")
        turns = [self.READS[0]] + [turn for key in self.long_history
                                   for turn in (("get_node",dict(id=key)), ("get_node",dict(id=key,include="body")))]
        self.assertEqual(self.replay(turns + self.READS[3:] + [self.LINK, self.receipt()]), self.summary)
        for i in (1, 3):
            told = json.loads(self.told[i])
            self.assertEqual(told["reason"], "answer_long")
            self.assertIn("include body", told["error"])
            self.assertNotIn("private", self.told[i])

    def test_a_long_body_stops_the_task(self):
        for key in ("target", "instruction"):
            self.long_body = (key,)
            with self.subTest(key=key), self.assertRaisesRegex(ListenerRefused, "^context_long$"):
                self.replay_again(self.READS[:1] + [("get_node",dict(id=key)), ("get_node",dict(id=key,include="body"))])

    def test_a_body_that_came_cut_stops_the_task(self):
        self.cut_body = ("target",)
        with self.assertRaisesRegex(ListenerRefused, "^context_long$"):
            self.replay(self.READS[:1] + [("get_node",dict(id="target",include="body"))])

    def test_a_refused_tool_that_left_the_list_counts_as_a_change(self):
        assignment = Assignment(self.agent, "task", "target", self.policy, lambda *a: None)
        for name, failed in (("rules", False), ("gone", True), ("rules", True)):
            assignment.note_failure(name)
            self.assertEqual(assignment.failed, failed)

    def test_a_record_not_shown_does_not_count_as_read(self):
        self.long_history = ("b",)
        again = ("get_node",dict(id="b",include="body"))
        self.assertEqual(self.replay(self.READS + [self.LINK, again, self.LINK, self.receipt()]), self.summary)
        self.assertEqual([json.loads(self.told[i])["reason"] for i in (5, 6)], ["answer_long", "not_read"])

    def test_a_read_that_failed_leaves_no_change_open(self):
        """one refused read, nothing to change: no receipt could be saved, and the task ended with none"""
        self.summary = "No change: current sources match."
        for wrong in (("refused",{}), ("fails",{}), ("long",{}), ("no_tool",{}), self.receipt(version="2")):
            with self.subTest(wrong=wrong[0]):
                self.assertEqual(self.replay_again(self.READS + [wrong, self.receipt()]), self.summary)

    def test_a_change_that_failed_is_not_unchanged(self):
        self.summary = "No change: current sources match."
        dry = (self.LINK[0], dict(self.LINK[1], dry_run=True))
        with self.assertRaisesRegex(ListenerRefused, "^change_refused$"):
            self.replay(self.READS + [dry, self.receipt()])
        self.assertIn("without dry_run", self.told[6])
        self.assertIn("may not end as unchanged", self.told[7])
        self.summary = "verified link"
        self.assertEqual(self.replay_again(self.READS + [dry, self.LINK, self.receipt()]), self.summary)

    def test_a_text_that_ends_nothing_is_told_what_is_left(self):
        self.replay(self.READS + ["end_turn", self.LINK, "end_turn", self.receipt()])
        self.assertIn("Your text ends nothing", self.told[6])
        self.assertIn("make the change, or start the summary", self.told[6])
        self.assertIn("says what changed", self.told[8])

    def test_the_log_holds_codes_only(self):
        with self.assertLogs(level="WARNING") as log:
            self.replay(self.READS + [("odd",{}), ("no_tool",{}), self.LINK, self.receipt()])
        self.assertIn("MCP task goes on: refused", log.output[0])
        self.assertIn("MCP task goes on: no_such_tool", log.output[1])
        self.assertNotIn("private", str(log.output))

    def test_what_the_model_cost_is_on_the_task(self):
        self.core.toolsession.new_session = lambda person: "session"
        self.policy.update({name: name for name in ("claim", "report", "finish", "fail")})
        self.tools.update({name: (dict(id=name, vouched=True),) for name in ("claim", "finish", "fail")})
        self.agent.dispatch, self.agent.bind = lambda *a: (self.b, 100), lambda *a: None
        self.core.toolsession.lease_of = lambda *a: {"job":job["id"]}
        job = dict(id="4b1f2a52-6f0c-4a57-9d6c-0d1a7b1f0c11", rev=1, body=dict(submission="100.x"))
        for error, said in ((None, "verified link ($0.0130)"), (ListenerRefused("no_receipt"), "(no_receipt, $0.0130)")):
            sent = []
            def execute(*a, error=error):
                self.agent.spent({"micro_usd":12000}); self.agent.spent({"micro_usd":1000}); self.agent.spent(None)
                if error:
                    raise error
                return self.summary
            self.agent.call = lambda name, **args: sent.append((name, args)) or {"rev": 2}
            with self.subTest(error=error), patch.object(self.agent, "execute", execute):
                self.agent.update(job, self.action)
                self.assertTrue(sent[1][1]["next"].endswith(said), sent[1])

    def test_wrong_lease(self):
        self.core.toolsession.lease_of = lambda *a: {"job":"another"}
        with self.assertRaises(ListenerRefused):
            self.execute()
        self.assertFalse(self.seen)

    def test_a_stop_says_why(self):
        """the person reads what to do, the log names the reason, and neither holds the error's own text"""
        class Stale(Exception):
            status = 409
        private = "text of a private record"
        cases = [(ListenerRefused(code), code) for code in STOPPED] + [
            (ListenerRefused(private), "unknown"), (ListenerRefused(None), "unknown"), (ListenerRefused(), "unknown"),
            (ResearchError("budget_exceeded"), "budget_exceeded"), (ResearchError(private), "unknown"),
            (Stale(private), "lost_race"), (TimeoutError(private), "unavailable"), (KeyError(private), "unknown")]
        job = dict(id="4b1f2a52-6f0c-4a57-9d6c-0d1a7b1f0c11", rev=1, body=dict(submission="100.x"))
        self.core.toolsession.new_session = lambda person: "session"
        self.policy.update({name: name for name in ("claim", "report", "finish", "fail")})
        self.tools.update({name: (dict(id=name, vouched=True),) for name in ("claim", "fail")})
        self.agent.dispatch = lambda *a: (self.b, 100)
        self.agent.bind = lambda *a: None
        for error, code in cases:
            sent = []
            self.agent.call = lambda name, **args: sent.append((name, args)) or {"rev": 2}
            with self.subTest(error=repr(error)), patch.object(self.agent, "execute", side_effect=error), \
                    self.assertLogs(level="WARNING") as log:
                self.assertEqual(stop_code(error), code)
                self.agent.update(job, self.action)
                self.assertEqual([name for name, _ in sent], ["claim", "fail"])
                self.assertEqual(sent[1][1]["next"], f"{STOPPED[code]} ({code})")
                self.assertIn(" " + code, log.output[0])
                self.assertNotIn(private, log.output[0] + str(sent))
        self.assertEqual(STOPPED["core_unavailable"], STOPPED["unavailable"])
        self.assertTrue(all(len(words) <= 200 for words in STOPPED.values()))


if __name__ == "__main__":
    unittest.main()
