#!/usr/bin/env python3
"""stt_probe — STT round trip for real speech windows: N requests per window length, at a given concurrency."""
import base64, json, os, sys, time, io, wave, random, statistics as st, urllib.request, concurrent.futures as cf
URL, TOK = os.environ["STT_URL"], os.environ["STT_TOKEN"]
clips = json.load(open(sys.argv[1])); conc = int(sys.argv[2]); per = int(sys.argv[3])
def pcm(c):
    raw = base64.b64decode(c["b64"]); i = raw.index(b"data") + 8; return raw[i:i + (len(raw) - i) // 2 * 2]
speech = b"".join(pcm(c) for c in clips)
def wav(sec):
    o = random.randint(0, len(speech) // 2 - int(sec * 16000) - 1) * 2
    b = io.BytesIO(); w = wave.open(b, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(speech[o:o + int(sec * 16000) * 2]); w.close(); return b.getvalue()
def req(sec):
    bd = "----spd%d" % random.randint(0, 1 << 30); body = wav(sec)
    parts = [f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode(), body, b"\r\n"]
    for k, v in (("model", "large-v3-turbo"), ("response_format", "verbose_json"), ("language", "en"), ("timestamp_granularities", "word")):
        parts.append(f"--{bd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    parts.append(f"--{bd}--\r\n".encode())
    r = urllib.request.Request(URL, data=b"".join(parts), headers={"Content-Type": f"multipart/form-data; boundary={bd}", "Authorization": f"Bearer {TOK}"})
    t = time.time()
    try:
        urllib.request.urlopen(r, timeout=120).read(); ok = 200
    except urllib.error.HTTPError as e: ok = e.code
    except Exception: ok = -1
    return sec, time.time() - t, ok
jobs = [s for s in (2, 5, 10, 15, 25) for _ in range(per)]; random.shuffle(jobs)
with cf.ThreadPoolExecutor(conc) as ex: res = list(ex.map(req, jobs))
print(f"concurrency {conc}: status counts {dict((k, sum(1 for r in res if r[2]==k)) for k in set(r[2] for r in res))}")
for s in (2, 5, 10, 15, 25):
    xs = sorted(r[1] for r in res if r[0] == s and r[2] == 200)
    if xs: print(f"  {s:>2}s audio: n={len(xs)} p50={xs[len(xs)//2]:.2f}s p90={xs[int(.9*(len(xs)-1))]:.2f}s")
