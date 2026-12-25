"""The agent's way into the core: one person's tool calls, each in a session of that person.

`core` is what `server/app.py` `agent_core()` hands in at start: the API's functions this agent calls, by name. Nothing here imports it, so the agent
runs against a stand-in with the same names.
"""
from core.api.runs.agent_answers import body as body   # asked of this file by the others


def first(result):
    return result["results"][0] if "tool" in result else result


class CoreDoor:
    """Reads and tool calls as one person. A job is claimed, reported on and ended through `call`."""
    def __init__(self, core, person):
        self.core, self.person = core, person

    def call(self, tool, **args):
        self.core.not_ended(self.person)
        return first(self.core.mcp.call_tool(self.person, tool, args, session=self.core.AGENT.session))

    def bind(self, session=None):
        self.core.take_thread_state(None)
        self.core.AGENT.v = self.core.mcpauth.AGENT
        self.core.AGENT.session = session

    def get(self, node):
        result = self.call("get_node", id=node, include="body")
        return result.get("node", result)

    def find(self, kind, skip=frozenset(), **filters):
        args = dict(kind=kind, lim=100)
        if filters:
            args["where"] = {"all": [{"path":"record."+k, "op":"eq", "value":v} for k,v in filters.items()]}
        while True:
            result = self.call("find", **args)
            for hit in result["results"]:
                if hit["id"] not in skip:
                    yield self.get(hit["id"])
            cursor = result.get("next_cursor") or result.get("cursor")
            if not cursor or cursor == args.get("cursor"):
                return
            args["cursor"] = cursor
