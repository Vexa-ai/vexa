"""What can be known about a load run without a brain.

    python test_load.py
"""
import asyncio
import json

import arrivals
import compare
import made


def test_requests_are_due_whether_or_not_the_last_one_ended():
    assert arrivals.due(4, 1) == [0, 0.25, 0.5, 0.75]


def test_a_wait_before_the_door_counts():
    """One place at the door and answers of 50 ms, asked for every 10 ms: the last of ten waits for all before it."""
    async def go():
        door = asyncio.Lock()

        async def ask(n):
            async with door:
                await asyncio.sleep(0.05)
            return 200
        return await arrivals.at_rate(100, 0.1, ask)
    answers = asyncio.run(go())
    assert len(answers) == 10 and answers[-1][0] > 350, answers


def test_a_connection_is_used_again_and_a_dead_server_is_no_answer():
    async def go():
        opened = []

        async def serve(reader, writer):
            opened.append(1)
            while await reader.readline():
                while (await reader.readline()).strip():
                    pass
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 7\r\n\r\n{\"a\":1}")
        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        c = arrivals.Connections(server.sockets[0].getsockname()[1])
        assert [await c.ask("GET", "/", "t") for _ in range(3)] == [(200, {"a": 1})] * 3
        assert len(opened) == 1
        for _, writer in c.free:
            writer.close()
        server.close()
        c.free.clear()
        assert (await c.ask("GET", "/", "t"))[0] == 0
    asyncio.run(go())


def test_told():
    assert arrivals.told([(n, 200) for n in range(100)] + [(5000, 503)]) == {"asked": 101, "median": 50, "p95": 95, "p99": 99, "not_ok": {"503": 1}}


def test_the_same_data_every_time():
    import random
    assert made.own(1, 2) == made.own(1, 2) != made.own(2, 1)
    assert made.own(1, 2)[14] == "8"
    assert made.task(random.Random(3), "x") == made.task(random.Random(3), "x")
    assert json.loads(made.task(random.Random(3), "x"))["kind"] == "Parcel"


def test_a_new_version_changes_nothing_else():
    import os
    import tempfile
    import run
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "package.py")
        for before, after in (('p = Package("A", "1.9.0")  # 1.8.0', 'p = Package("A", "1.10.0")  # 1.8.0'), ('Package(\n    "A", "0.1.2", uses={"B": "^1.0"})', 'Package(\n    "A", "0.2.2", uses={"B": "^1.0"})')):
            with open(path, "w") as f:
                f.write(before)
            run.next_version(path)
            with open(path) as f:
                assert f.read() == after


def test_packages_go_in_after_what_they_use():
    import run
    assert run.waves({"a": set(), "b": {"a"}, "c": {"a", "b"}, "d": {"a", "elsewhere"}}) == [["a"], ["b", "d"], ["c"]]
    assert run.meets("1.2", "1.3.0") and run.meets("0.2.3", "0.2.4")
    assert not run.meets("1.2", "2.0.0") and not run.meets("0.2.3", "0.3.0") and not run.meets("1.2", "1.1.9")
    assert sorted(run.that_fit({"a": ("1.0.0", {}), "b": ("1.0.0", {"a": "2.0"}), "c": ("1.0.0", {"b": "1.0"}), "d": ("1.0.0", {"a": "1.0"})})) == ["a", "d"]


def test_a_stopped_run_goes_on():
    import os
    import tempfile
    import run
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "out.json")
        kept = run.begun_before(path, "small", "/tree")
        assert kept["whole"] == kept["lines"] == []
        kept.update(whole=["cases"], lines=[{"during": "cases"}, {"during": "people"}])
        run.save(path, kept)
        again = run.begun_before(path, "small", "/tree")
        assert again["whole"] == ["cases"] and again["lines"] == [{"during": "cases"}]
        try:
            run.begun_before(path, "full", "/tree")
        except SystemExit:
            return
        raise AssertionError("figures of two sizes would stand in one file")


def test_only_what_is_really_slower_is_named():
    def run(ms, bad=None):
        return {"lines": [{"part": "cases", "what": "a", "size": "small", "median": ms, "p95": 10, "p99": 10, "not_ok": bad or {}}]}
    assert compare.slower(run(10), run(11)) == ([], [])
    assert compare.slower(run(1), run(2.5)) == ([], [])
    assert compare.slower(run(10), run(20))[0] == [("cases a small", "median", 10, 20)]
    assert compare.slower(run(10), run(10, {"503": 1}))[0] == [("cases a small", "not_ok", {}, {"503": 1})]


def test_the_trace_sees_either_installer():
    """One asks through urlopen, the other through an opener of its own, which takes a refusal as an answer."""
    import http.server
    import os
    import subprocess
    import sys
    import tempfile
    import threading
    import phases

    class Door(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200 if asked.get("dry_run") or "method" in asked else 409)
            self.send_header("Server-Timing", 'app;dur=5.0, sql;desc="core_apply x1";dur=3.0')
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asks = """
import json, urllib.request as u
class AsItIs(u.HTTPErrorProcessor):
    http_response = https_response = lambda self, request, response: response
own, at = u.build_opener(AsItIs), "http://127.0.0.1:%d"
send = lambda how, path, body: how(u.Request(at + path, json.dumps(body).encode()), timeout=9).status
print(send(u.urlopen, "/mcp", {"method": "tools/call", "params": {"name": "find"}}), send(own.open, "/v1/apply", {"dry_run": True}), send(own.open, "/v1/apply", {"digest": "x"}))
""" % server.server_port
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run([sys.executable, "-c", asks], capture_output=True, text=True, env={
            "PYTHONPATH": os.path.join(os.path.dirname(os.path.abspath(__file__)), "trace"), "TRACE_TO": folder + "/trace", "PATH": os.environ["PATH"]})
        assert done.stdout.split() == ["200", "200", "409"], done
        with open(folder + "/trace") as f:
            lines = [json.loads(line) for line in f]
    server.shutdown()
    calls = [one for one in lines if "call" in one]
    assert [(one["call"], one["status"]) for one in calls] == [("find", 200), ("apply, look", 200), ("apply, write", 409)]
    assert all(one["app"] == 5 and one["sql"] == {"core_apply": [1, 3.0]} for one in calls)
    assert {name: part["tools"] for name, part in phases.split(lines).items()} == {
        "read": {"find": 1}, "look": {"apply, look": 1}, "after": {"apply, write": 1}}


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok   ", name)
