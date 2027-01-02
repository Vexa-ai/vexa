"""How long does an answer take when requests come at their own pace?

Each request has a moment when it is due, whether or not the ones before it have ended, and its time counts from that moment. A test
that waits for one answer before it asks again would show a stuck Brain as a quiet one.
"""
import asyncio
import json
import time


class Connections:
    """Plain HTTP/1.1 to one address. A connection is used again if the server keeps it open."""
    def __init__(self, port=8080, timeout=60):
        self.port, self.timeout, self.free = port, timeout, []

    async def ask(self, method, path, key, body=None):
        """(status, answer). Status 0 is no answer: refused, cut off or too late."""
        try:
            while True:
                used = bool(self.free)
                try:
                    return await asyncio.wait_for(self.once(method, path, key, body), self.timeout)
                except (ConnectionError, IndexError):          # no word came back
                    if not used:                               # one that was kept may have been closed meanwhile: that is no failure
                        raise
        except (OSError, EOFError, asyncio.TimeoutError, ValueError, IndexError):
            return 0, None

    async def once(self, method, path, key, body):
        reader, writer = self.free.pop() if self.free else await asyncio.open_connection("127.0.0.1", self.port)
        kept = False
        try:
            data = json.dumps(body).encode() if body is not None else b""
            head = ["%s %s HTTP/1.1" % (method, path), "Host: 127.0.0.1:%d" % self.port, "Authorization: Bearer " + key,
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
    """`ask(n)` is one request, and gives what came of it. -> [(milliseconds since it was due, what came)]"""
    start, tasks = time.perf_counter(), []

    async def one(n, moment):
        came = await ask(n)
        return (time.perf_counter() - start - moment) * 1000, came

    for n, moment in enumerate(due(rate, seconds)):
        await asyncio.sleep(max(0, moment - (time.perf_counter() - start)))
        tasks.append(asyncio.create_task(one(n, moment)))
    return await asyncio.gather(*tasks)


def told(answers, bound):
    """[(milliseconds, went as it should)] of one kind of request -> its line. It is slower than it may be when one in twenty is over `bound`."""
    ms = sorted(ms for ms, _ in answers)
    at = lambda share: round(ms[min(len(ms) - 1, int(share * len(ms)))], 1)
    failed = sum(not right for _, right in answers)
    return {"half": at(.5), "p95": at(.95), "p99": at(.99), "most": round(ms[-1], 1), "count": len(ms), "bound": bound, "failed": failed,
            "ok": not failed and at(.95) <= bound}
