"""The agent's way to a model: a signed request to the credential broker, which holds the person's key and budget.

`worker` is the core's worker module: it signs the request as the core and opens the broker's address. The broker
answers with the model's reply and what it cost, or with one of the reasons below.
"""
import datetime
import json
import urllib.error
import uuid


class ListenerRefused(Exception):
    pass


class ResearchError(Exception):
    pass


CHAT_FAILURES = {
    "inference_disabled": "Enable chat on your personal model connection and set an API budget.",
    "old_job": "Chat permission changed. Send a new message to use it.",
    "bad_model": "Choose a supported chat model in Models.",
    "budget_exceeded": "This request exceeds your personal API budget.",
    "usage_limit": "The personal usage limit was reached.",
    "duplicate_request": "This request was already processed. Check this conversation for the reply.",
    "provider_refused": "The model provider declined this request. Check the connection.",
    "bad_model_response": "The reply was interrupted or invalid. No final answer was saved.",
    "changed": "The saved connection changed. Review it before sending again.",
    "not_found": "Your personal connection is unavailable.",
    "core_unavailable": "No answer for now. Send this again in a few minutes.",
}


def read_chat(response, progress, tools=False, task=False):
    previous = ""
    size = 0
    while True:
        line = response.readline(65537)
        size += len(line)
        if not line.endswith(b"\n") or len(line) > 65536 or size > 16 * 1024 * 1024:
            raise ValueError("incomplete chat response")
        event = json.loads(line)
        if "draft" in event:
            text = event["draft"]
            if not isinstance(text, str) or not text.startswith(previous) or len(text) > 4000:
                raise ValueError("invalid chat response")
            progress(text)
            previous = text
        elif event.get("status") == "ok":
            answer = event["answer"]
            block, = answer["content"]
            if tools and answer.get("stop_reason") == "tool_use":
                if block["name"] not in (("brain_mcp", "public_web_search") if task else ("brain_mcp",)) or block["type"] != "tool_use" or not isinstance(block["input"], dict):
                    raise ValueError("invalid tool response")
            elif block["type"] != "text" or not block["text"].startswith(previous):
                raise ValueError("invalid text response")
            return event
        else:
            raise ListenerRefused(event.get("reason"))


def signed(worker, person, connection, job, created, model, *, operation="messages", progress=None, **turn):
    args = dict(job=job, created=created, model=model, **turn)
    if operation in ("chat", "chat_tools") and progress is not None:
        args["stream"] = True
    request = worker.signed("/own", {"v": 1, "own": "inference", "as": person, "groups": [],
        "sent_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "nonce": uuid.uuid4().hex, "record": connection,
        "call": operation, "args": args})
    try:
        with worker.OPENER.open(request, timeout=130) as response:
            if operation in ("chat", "chat_tools") and progress is not None:
                result = read_chat(response, progress, operation == "chat_tools", turn.get("task",False))
            else:
                result = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as error:
        if error.code == 409 or (operation in ("chat", "chat_tools") and error.code in (404, 503)):
            try:
                reply = json.loads(error.read(4096))
                reason = reply.get("reason") if isinstance(reply, dict) else None
            except (ValueError, RecursionError):
                reason = None
            if operation in ("chat", "chat_tools") and reason in CHAT_FAILURES:
                raise ListenerRefused(reason) from None
            if operation == "web_search" and reason in (
                    "inference_disabled", "old_job", "budget_exceeded", "bad_model", "duplicate_request"):
                raise ResearchError(reason) from None
            if operation == "messages" and reason in (
                    "inference_disabled", "old_job", "bad_job", "bad_model", "budget_exceeded", "usage_limit"):
                raise ListenerRefused(reason) from None
            raise RuntimeError("request refused") from None
        raise
    if result["status"] != "ok":
        raise RuntimeError("broker unavailable")
    return result["answer"]
