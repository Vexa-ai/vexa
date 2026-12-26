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
            return {"result":{"tools":[{"name":n} for n in ["rules","receipt","link_items","get_node"]]}}
        self.assertEqual(msg["method"], "tools/call")
        self.seen.append(msg["params"])
        name,args = msg["params"]["name"],msg["params"]["arguments"]
        if name == "get_node":
            value = self.read(name, **args)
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
            self.core.mcp.handle = lambda *a, refusal=refusal, **kw: {"result": {"isError": True, "structuredContent": refusal}}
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
                self.assertEqual(sent[1][1]["next"], STOPPED[code])
                self.assertIn(" " + code, log.output[0])
                self.assertNotIn(private, log.output[0] + str(sent))
        self.assertEqual(STOPPED["core_unavailable"], STOPPED["unavailable"])
        self.assertTrue(all(len(words) <= 200 for words in STOPPED.values()))


if __name__ == "__main__":
    unittest.main()
