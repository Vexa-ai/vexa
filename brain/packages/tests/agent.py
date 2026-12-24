"""An agent as the brain meets it: one session over /mcp, with a person's token. For tests only."""
import json
import urllib.error
import urllib.request

PROTOCOL = "2025-06-18"


class Refused(Exception):
    """What the brain said no with, as it came"""


class Agent:
    def __init__(self, origin, token):
        self.url, self.token, self.session, self.asked = origin + "/mcp", token, None, 0
        self.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "packages-tests", "version": "1"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, tool, arguments):
        """What a tool answers; Refused when it is refused"""
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        answer = result.get("structuredContent") or json.loads(result["content"][0]["text"])
        if result.get("isError"):
            raise Refused(json.dumps(answer))
        return answer

    def rpc(self, method, params):
        self.asked += 1
        answer = self.send({"jsonrpc": "2.0", "id": self.asked, "method": method, "params": params})
        if "error" in answer:
            raise Refused(json.dumps(answer["error"]))
        return answer["result"]

    def send(self, message):
        """One message, and its answer: JSON as it is, or the one event of a stream; None when there is none"""
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json", "MCP-Protocol-Version": PROTOCOL,
                   "Accept": "application/json, text/event-stream", **({"Mcp-Session-Id": self.session} if self.session else {})}
        request = urllib.request.Request(self.url, json.dumps(message).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                self.session = response.headers.get("Mcp-Session-Id") or self.session
                lines = response.read().decode().splitlines()
        except urllib.error.HTTPError as error:
            raise Refused("%d %s" % (error.code, error.read().decode(errors="replace"))) from error
        found = [line.removeprefix("data:").strip() for line in lines]
        return next((json.loads(line) for line in found if line.startswith("{")), None)
