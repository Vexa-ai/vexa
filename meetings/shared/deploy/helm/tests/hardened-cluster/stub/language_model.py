"""Stand-in for the model inside the cluster's network: OpenAI-compatible chat/completions, tool calls and streaming."""
import json
import uuid

REPLY = "bank-profile stub model: the turn reached the in-cluster model."


class LanguageModel:
    def get_model(self):
        if self.path.rstrip("/").endswith("/models"):
            return self.send(200, {"object": "list", "data": [{"id": "bank-stub", "object": "model"}]})
        self.send(200, {"ok": True})

    def post_model(self):
        req = json.loads(self.body() or b"{}")
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self.send(404, {"error": {"message": "not here"}})
        model = req.get("model") or "bank-stub"
        tools = req.get("tools") or []
        usage = {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22}
        if req.get("tool_choice") == "required" and tools:
            # The harness's one-off tool-calling check: answer with a call to the tool it offered.
            name = tools[0].get("function", {}).get("name", "noop")
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_" + uuid.uuid4().hex[:8], "type": "function",
                 "function": {"name": name, "arguments": "{}"}}]}
            return self.send(200, {"id": "c1", "object": "chat.completion", "model": model,
                                   "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}],
                                   "usage": usage})
        if not req.get("stream"):
            return self.send(200, {"id": "c1", "object": "chat.completion", "model": model,
                                   "choices": [{"index": 0, "message": {"role": "assistant", "content": REPLY},
                                                "finish_reason": "stop"}], "usage": usage})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        frames = [{"choices": [{"index": 0, "delta": {"role": "assistant", "content": REPLY[:20]}}]},
                  {"choices": [{"index": 0, "delta": {"content": REPLY[20:]}}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                  {"choices": [], "usage": usage}]
        for f in frames:
            f.update({"id": "c1", "object": "chat.completion.chunk", "model": model})
            self.wfile.write(b"data: " + json.dumps(f).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True
