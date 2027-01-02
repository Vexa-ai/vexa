"""Send invented keys in every place one may stand, and read what Edge wrote: no header, no query, no key, in the access log, the error log or the proxy's own lines.

    logs.py <https port> <http port> <Edge's log file> <the status the requests must get: 200, or 503 with the API gone>
"""
import json
import pathlib
import sys
import time

from send import send

HEADERS = {"X-API-Key": "invented-key-in-header", "Authorization": "Bearer invented-key-in-bearer", "Cookie": "session=invented-key-in-cookie",
           "Referer": "https://brain.example.test/x?code=invented-key-in-referer"}
REQUESTS = [
    {"method": "GET", "target": "/v1/nodes?api_key=invented-key-in-query", "headers": HEADERS},
    {"method": "POST", "target": "/mcp?api_key=invented-key-in-query", "headers": HEADERS, "body_bytes": 10},
    {"method": "GET", "target": "https://ann:invented-key-in-name@brain.example.test/v1/nodes#invented-key-in-fragment", "headers": HEADERS},
    {"method": "GET", "target": "a+b.1://ann:invented-key-in-name@brain.example.test/v1/nodes", "headers": HEADERS},
]
OVER_HTTP = {"method": "GET", "target": "/any-page?api_key=invented-key-in-query", "headers": HEADERS, "way": "http"}


def main():
    https_port, http_port, log, status = int(sys.argv[1]), int(sys.argv[2]), pathlib.Path(sys.argv[3]), int(sys.argv[4])
    wrong = []
    for request, expected in [*((r, status) for r in REQUESTS), (OVER_HTTP, 308)]:
        got, headers, body = send(request, https_port, http_port)
        if got == 503 and (headers.get("retry-after"), json.loads(body)["reason"]) != ("5", "away"):
            wrong.append(f"{request['method']} {request['target']}: not the words of the API for a Brain that is away")
        if got != expected:
            wrong.append(f"{request['method']} {request['target']}: status {got}, not {expected}")
    time.sleep(1)   # the last lines of the log
    lines = {"http.log.access": 0, "http.log.error": 0, "http.handlers.reverse_proxy": 0}
    for line in log.read_text().splitlines():
        read = json.loads(line) if line.startswith("{") else {}
        logger, request = read.get("logger", "Edge itself"), read.get("request", {})
        for kind in lines:
            lines[kind] += logger.startswith(kind)
        if "invented-key" in line:
            wrong.append(f"a key is in a line of {logger}")
        if "?" in request.get("uri", ""):
            wrong.append(f"a query is in a line of {logger}")
        if "headers" in request or "resp_headers" in read or "headers" in read:
            wrong.append(f"headers are in a line of {logger}")
    if lines["http.log.access"] != 5 or lines["http.log.error"] != (4 if status == 503 else 0) or not lines["http.handlers.reverse_proxy"]:
        wrong.append(f"not the lines expected, so nothing was proved: {lines}")
    api = "gone" if status == 503 else "there"
    for problem in sorted(set(wrong)):
        print(f"FAIL  the logs, with the API {api}: {problem}")
    if not wrong:
        print(f"the logs hold no header, no query and no key  (the API {api})")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
