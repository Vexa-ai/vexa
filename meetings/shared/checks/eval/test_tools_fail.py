"""counting_matrix, judge and the namer-corpus reducer on their failure paths: a run that checked nothing fails,
a docker exec that failed says so, judge prints the window it scores, and the reducer reads one named session.

    python test_tools_fail.py
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp())
failed = 0


def check(name: str, cond: bool, detail: object = "") -> None:
    global failed
    print(f"  {'✅' if cond else '❌'} {name}" + ("" if cond else f"  — {detail}"))
    failed += not cond


def run(args: list[str], env: dict[str, str], stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], input=stdin, env={"PATH": os.environ["PATH"], **env},
                          capture_output=True, text=True, timeout=60)


# counting_matrix: no fixture at all is a failure, not a pass.
r = run([str(HERE / "src" / "counting_matrix.py")], {"EVAL_STORE": str(TMP / "none")})
check("counting_matrix with no fixtures exits 1", r.returncode == 1, (r.returncode, r.stdout[-300:]))

# counting_matrix: a docker exec that failed is reported as such.
fx = TMP / "count-solo-1to20"
fx.mkdir()
(fx / "3-segments.jsonl").write_text(json.dumps({"text": "one two", "start": 0, "end": 1, "speaker": "A"}) + "\n")
(fx / "truth.jsonl").write_text(json.dumps({"numbers": [1, 2]}) + "\n")

def runnable_dir() -> Path:
    """A folder where a script may run: a temporary folder may be mounted noexec."""
    for root in (TMP, Path("/var/tmp"), Path.home()):
        try:
            d = Path(tempfile.mkdtemp(dir=root))
            (d / "docker").write_text("#!/bin/sh\necho 'No such container' >&2\nexit 1\n")
            (d / "docker").chmod(0o755)
            subprocess.run([str(d / "docker")], capture_output=True)
            return d
        except OSError:
            continue
    raise SystemExit("no folder here lets a script run")


bin_dir = runnable_dir()
r = run([str(HERE / "src" / "counting_matrix.py"), str(fx)], {"PATH": f"{bin_dir}:{os.environ['PATH']}"})
check("counting_matrix exits 1 and names a failed docker exec",
      r.returncode == 1 and "docker exec" in r.stderr and "No such container" in r.stderr, (r.returncode, r.stderr[-300:]))

# judge: the window it scores is printed.
truth = TMP / "truth.jsonl"
truth.write_text("".join(json.dumps({"startMs": s * 1000, "endMs": s * 1000 + 2000, "ru": "Анна", "en": "Anna"}) + "\n"
                         for s in (0, 400, 600)))
transcript = TMP / "transcript.json"
transcript.write_text(json.dumps({"segments": [{"start": s, "end": s + 2, "text": "anna here", "speaker": "spk-Anna"}
                                               for s in (2, 402, 602)]}))
env = {"TRUTH_LOG": str(truth), "TRANSCRIPT_FILE": str(transcript)}
r = run([str(HERE / "src" / "judge.py")], env)
check("judge prints the window it scores", r.returncode == 0 and "last 260s (JUDGE_WINDOW_S): 2 of 3 truth turns" in r.stdout,
      (r.returncode, r.stdout[:300], r.stderr[-300:]))
r = run([str(HERE / "src" / "judge.py")], {**env, "JUDGE_WINDOW_S": "1000"})
check("JUDGE_WINDOW_S widens it", r.returncode == 0 and "3 of 3 truth turns" in r.stdout, (r.returncode, r.stdout[:300]))

# The remote reducer, against a stand-in for object storage holding two sessions of one meeting.
fake = TMP / "fake"
fake.mkdir()
(fake / "boto3.py").write_text('''
import io, json, os
OBJECTS = json.load(open(os.environ["FAKE_S3"]))
class _Body(io.BytesIO):
    def iter_chunks(self, n):
        while chunk := self.read(n):
            yield chunk
class _Pages:
    def paginate(self, Bucket, Prefix):
        return [{"Contents": [{"Key": k} for k in sorted(OBJECTS) if k.startswith(Prefix)]}]
class _Client:
    def get_paginator(self, name):
        return _Pages()
    def get_object(self, Bucket, Key):
        return {"Body": _Body(OBJECTS[Key].encode())}
def client(*args, **kwargs):
    return _Client()
''')
hint = json.dumps({"type": "hint", "t": 5, "name": "Ann"})
objects = {f"signal/7/m1/{s}/captured-signal.jsonl": hint + "\n" for s in ("sess-a", "sess-b")}
(TMP / "objects.json").write_text(json.dumps(objects))
reducer = run([str(HERE / "namer-corpus" / "normalize.py"), "--emit-remote-reducer"], {}).stdout
(fake / "reducer.py").write_text(reducer)
env = {"PYTHONPATH": str(fake), "FAKE_S3": str(TMP / "objects.json"), "S3_ENDPOINT": "http://s3.test",
       "S3_ACCESS_KEY": "test", "S3_SECRET_KEY": "test"}
r = run([str(fake / "reducer.py"), "m1"], env)
check("the reducer refuses to guess the owner's folder", r.returncode == 1 and "SIGNAL_PREFIX" in r.stdout, (r.returncode, r.stdout))
r = run([str(fake / "reducer.py"), "m1"], {**env, "SIGNAL_PREFIX": "signal/7"})
check("two sessions of one meeting are named, not merged or picked",
      r.returncode == 1 and json.loads(r.stdout or "{}").get("sessions") == ["sess-a", "sess-b"], (r.returncode, r.stdout))
r = run([str(fake / "reducer.py"), "m1"], {**env, "SIGNAL_PREFIX": "signal/7", "SIGNAL_SESSION": "sess-b"})
out = json.loads(gzip.decompress(base64.b64decode(r.stdout))) if r.returncode == 0 and r.stdout else {}
check("SIGNAL_SESSION reads that session", out.get("session") == "sess-b" and out.get("hints") == [{"t": 5, "name": "Ann", "isEnd": False}],
      (r.returncode, r.stdout[:200], r.stderr[-200:]))

# normalize: a refusal saved as the documented .b64 file is reported with its reason.
sys.path.insert(0, str(HERE / "namer-corpus"))
import normalize  # noqa: E402

blob = TMP / "m1.b64"
blob.write_text(json.dumps({"meeting": "m1", "error": "set SIGNAL_SESSION to one of these", "sessions": ["a", "b"]}) + "\n")
got = normalize.do_blob("m1", str(blob), str(TMP / "out"))
check("a refusal in a saved reduction is the tape's exclusion, with its reason",
      got == {"id": "m1", "excluded": "set SIGNAL_SESSION to one of these", "sessions": ["a", "b"]}, got)

print(f"\n{'❌' if failed else '✅'} eval tools: {failed} check(s) failed" if failed else "\n✅ eval tools: failure paths say so")
sys.exit(1 if failed else 0)
