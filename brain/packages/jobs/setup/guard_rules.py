from pkg import Declaration


# The core keeps the practice the person's: in a session that ever claimed a job, it refuses
# writing an in_use JobRule (or a proposed one to in_use), editing or ending a JobPractice, and adding or removing links from an
# in_use rule, through any tool, the generic batch included. propose_rule, a proposed rule's words and followed stay allowed.
class GuardRules(Declaration):
    key = "lease.guard:JobRule"
    value = {"allow": {"state": "proposed"}}


class GuardPractices(Declaration):
    key = "lease.guard:JobPractice"
    value = {}


class InboxJobsWaiting(Declaration):
    """every tool reply tells a session the agent jobs waiting that it may claim: what, and what it waits for"""
    key = "inbox:jobs-waiting"
    value = {"title": "Agent jobs waiting: claim_agent_job those written by you or your automations", "kind": "AgentJob",
             "where": {"all": [{"path": "record.stage", "op": "eq", "value": "waiting"}]}, "show": ["title", "needs"], "lim": 10}
