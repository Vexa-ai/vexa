"""One question to a Brain that stands beside, and its answer."""
import http.client
import json

SECONDS = 60            # for one answer: far over every bound that is measured, so what is slow is measured and not broken off


def ask(method, path, body=None, key=None, port=8080, headers=None):
    """-> (status, answer): JSON when it is JSON, else the text and its type"""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=SECONDS)
    said = dict(headers or {})
    if key:
        said["Authorization"] = "Bearer " + key
    if body is not None:
        said["Content-Type"] = "application/json"
    try:
        connection.request(method, path, json.dumps(body) if body is not None else None, said)
        answer = connection.getresponse()
        raw, kind = answer.read(), answer.getheader("Content-Type") or ""
    finally:
        connection.close()
    if kind.startswith("application/json"):
        return answer.status, json.loads(raw or b"null")
    return answer.status, {"type": kind, "text": raw.decode(errors="replace")}
