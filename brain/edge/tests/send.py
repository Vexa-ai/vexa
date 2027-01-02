"""Send every request of cases.json to a running Edge, and those of the contract api that are about it, and say which ones were answered wrongly.

A request is written to the socket as it stands: a client library would clean the very targets that matter here.

    send.py <https port> <http port> <Edge's log file> confirm=on|off published=on|off connections=on|off pages=on|off proxy=on|off
"""
import json
import pathlib
import socket
import ssl
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from shared.contracts import examples  # noqa: E402

CASES = json.loads((pathlib.Path(__file__).parent / "cases.json").read_text())


def request_bytes(case):
    """The request as written on the wire; the connection closes after the answer."""
    lines = [f"{case['method']} {case['target']} HTTP/1.1", f"Host: {case.get('host', CASES['host'])}", "Connection: close"]
    lines += [f"{name}: {value}" for name, value in case.get("headers", {}).items()]
    size = case.get("body_bytes", 0)
    if case["method"] == "POST" or size:
        lines.append(f"Content-Length: {size}")
    return "\r\n".join(lines).encode() + b"\r\n\r\n", b"x" * size


def send(case, https_port, http_port):
    """(status, headers in lower case, body) of the answer; ("no handshake", {}, "") when TLS is refused."""
    plain = case.get("way") == "http"
    connection = socket.create_connection(("127.0.0.1", http_port if plain else https_port), timeout=15)
    if not plain:
        trust_the_stand = ssl.create_default_context()
        trust_the_stand.check_hostname, trust_the_stand.verify_mode = False, ssl.CERT_NONE   # its issuer is made for the run
        trust_the_stand.set_alpn_protocols(["http/1.1"])
        try:
            connection = trust_the_stand.wrap_socket(connection, server_hostname=case.get("handshake", CASES["host"]))
        except ssl.SSLError:
            return "no handshake", {}, ""
    head, body = request_bytes(case)
    try:
        connection.sendall(head)
        connection.sendall(body)
    except OSError:
        pass   # a body over the limit: Edge answers and closes before the end
    answer = b""
    try:
        while part := connection.recv(65536):   # to the end: the request says the connection closes
            answer += part
    except OSError:
        pass
    connection.close()
    top, _, body = answer.decode("latin-1").partition("\r\n\r\n")
    lines = top.split("\r\n")
    status = int(lines[0].split()[1]) if lines[0].startswith("HTTP/") else "no answer"
    return status, {name.lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}, body


def wrong(case, status, headers, body):
    """What is wrong with this answer, or None."""
    if status != case["status"]:
        return f"status {status}, not {case['status']}"
    if status == "no handshake":
        return None
    by = headers.get("x-answered-by", "edge")
    if by != case["by"]:
        return f"answered by {by}, not {case['by']}"
    if "location" in case and headers.get("location") != case["location"]:
        return f"sent to {headers.get('location')}"
    if case.get("way") != "http" and by != "edge" and "strict-transport-security" not in headers and case["target"].startswith("/"):
        return "no Strict-Transport-Security"
    if by != "edge":
        if "got" in case and body != case["got"]:
            return f"passed on as {body}"
        if "attempts_key" in case and headers.get("x-got-attempts-key") != case["attempts_key"]:
            return f"told to count by {headers.get('x-got-attempts-key')}"
        if case.get("no_key") and headers.get("x-got-key"):
            return f"passed on what the browser holds: {headers['x-got-key']}"
    return None


def hands_on(https_port, http_port):
    """The contract api: what Edge writes into a request, whatever the caller says of themselves. -> how many examples"""
    def take(asks):
        _, headers, _ = send({"method": "GET", "target": "/v1/health", "headers": asks["headers"]}, https_port, http_port)
        return {"CF-Connecting-IP": headers.get("x-got-attempts-key")}
    return examples.run("api", "edge", take, "handed_on")


def main():
    https_port, http_port, log = int(sys.argv[1]), int(sys.argv[2]), pathlib.Path(sys.argv[3])
    switches = dict(argument.split("=") for argument in sys.argv[4:])
    failed = ran = 0
    for case in CASES["cases"]:
        if any(switches[name] != value for name, value in case.get("when", {}).items()):
            continue
        ran += 1
        problem = wrong(case, *send(case, https_port, http_port))
        if problem:
            failed += 1
            print(f"FAIL  {case['name']}: {problem}")
    if switches["proxy"] == "off":   # behind a proxy the address is the one the proxy says: a case of its own
        ran += hands_on(https_port, http_port)
    time.sleep(1)   # the last line of the log
    written = log.read_text()
    for case in CASES["cases"]:
        if "not_in_log" in case and case["not_in_log"] in written:
            failed += 1
            print(f"FAIL  {case['name']}: {case['not_in_log']} is in the log")
    if '"uri"' not in written:
        failed += 1
        print("FAIL  the log holds no request, so nothing was proved about it")
    print(f"{ran - failed} of {ran} right  ({' '.join(sys.argv[4:])})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
