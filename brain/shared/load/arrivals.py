"""Ask a brain at a fixed rate and time the answers.

Each request has a moment when it is due, whether or not the ones before it have ended, and its time counts from that moment. A test
that waits for one answer before it asks again would show a stuck brain as a quiet one.
"""
import asyncio
import json
import time


class Connections:
    """Plain HTTP/1.1 to one address. A connection is used again if the server keeps it open."""
    def __init__(self, port, timeout=60):
        self.port, self.timeout, self.free = port, timeout, []

    async def ask(self, method, path, token, body=None):
        """(status, answer). Status 0 is no answer: refused, cut off or too late."""
        try:
            while True:
                used = bool(self.free)
                try:
                    return await asyncio.wait_for(self.once(method, path, token, body), self.timeout)
                except (ConnectionError, IndexError):          # no word came back
                    if not used:                               # one that was kept may have been closed meanwhile: that is no failure
                        raise
        except (OSError, EOFError, asyncio.TimeoutError, ValueError, IndexError):
            return 0, None

    async def once(self, method, path, token, body):
        reader, writer = self.free.pop() if self.free else await asyncio.open_connection("127.0.0.1", self.port)
        kept = False
        try:
            data = json.dumps(body).encode() if body is not None else b""
            head = ["%s %s HTTP/1.1" % (method, path), "Host: 127.0.0.1:%d" % self.port, "Authorization: Bearer " + token,
                    "Accept: application/json, text/event-stream", "Content-Length: %d" % len(data)]
            if data:
                head.append("Content-Type: application/json")
            writer.write("\r\n".join(head).encode() + b"\r\n\r\n" + data)
            first = await reader.readline()
            headers = {}
            while (line := (await reader.readline()).strip()):
                name, _, value = line.decode("latin-1").partition(":")
                headers[name.lower()] = value.strip()
            raw = await reader.readexactly(int(headers["content-length"])) if "content-length" in headers else await reader.read()
            kept = "content-length" in headers and first.startswith(b"HTTP/1.1") and headers.get("connection", "").lower() != "close"
            is_json = headers.get("content-type", "").startswith("application/json")
            return int(first.split()[1]), json.loads(raw) if is_json and raw else raw
        finally:
            if kept:
                self.free.append((reader, writer))
            else:
                writer.close()


def due(rate, seconds):
    """The moments, counted from the start, when a request begins."""
    return [n / rate for n in range(int(rate * seconds))]


async def at_rate(rate, seconds, ask):
    """`ask(n)` is one request -> its status. -> [(milliseconds since it was due, status)]"""
    start, tasks = time.perf_counter(), []

    async def one(n, moment):
        status = await ask(n)
        return (time.perf_counter() - start - moment) * 1000, status

    for n, moment in enumerate(due(rate, seconds)):
        await asyncio.sleep(max(0, moment - (time.perf_counter() - start)))
        tasks.append(asyncio.create_task(one(n, moment)))
    return await asyncio.gather(*tasks)


def at(values, share):
    """The value that this share of all is not above."""
    values = sorted(values)
    return round(values[min(len(values) - 1, int(share * len(values)))], 1) if values else None


def told(answers):
    """The line of a table: how many, the median, the 95th and 99th in a hundred, and everything that was no success, by status."""
    bad = {}
    for _, status in answers:
        if not (isinstance(status, int) and 200 <= status < 300):
            bad[str(status)] = bad.get(str(status), 0) + 1
    ms = [t for t, _ in answers]
    return {"asked": len(answers), "median": at(ms, .5), "p95": at(ms, .95), "p99": at(ms, .99), "not_ok": bad}
