#!/usr/bin/env python3
"""stt_load — open-loop STT load at a fixed request rate (prod-like), real speech windows.
usage: STT_URL=... STT_TOKEN=... stt_load.py <clips.json> <req_per_s> <seconds>"""
import base64, io, json, os, random, sys, threading, time, urllib.request, wave
URL, TOK = os.environ["STT_URL"], os.environ["STT_TOKEN"]
clips = json.load(open(sys.argv[1])); rate = float(sys.argv[2]); dur = float(sys.argv[3])
def pcm(c):
    raw = base64.b64decode(c["b64"]); i = raw.index(b"data") + 8; return raw[i:i + (len(raw) - i) // 2 * 2]
speech = b"".join(pcm(c) for c in clips)
LENS = [2, 3, 5, 5, 8, 8, 10, 12, 15]
def body(sec):
    o = random.randint(0, len(speech) // 2 - int(sec * 16000) - 1) * 2
    b = io.BytesIO(); w = wave.open(b, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(speech[o:o + int(sec * 16000) * 2]); w.close()
    bd = "----spd%d" % random.randint(0, 1 << 30)
    p = [f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode(), b.getvalue(), b"\r\n"]
    for k, v in (("model", "large-v3-turbo"), ("response_format", "verbose_json"), ("language", "en"), ("timestamp_granularities", "word")):
        p.append(f"--{bd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    p.append(f"--{bd}--\r\n".encode()); return bd, b"".join(p)
res = []; lock = threading.Lock()
def one(sec):
    bd, data = body(sec)
    r = urllib.request.Request(URL, data=data, headers={"Content-Type": f"multipart/form-data; boundary={bd}",
                                                         "Authorization": f"Bearer {TOK}", "X-API-Key": TOK})
    t = time.time()
    try: urllib.request.urlopen(r, timeout=120).read(); code = 200
    except urllib.error.HTTPError as e: code = e.code
    except Exception: code = -1
    with lock: res.append((sec, time.time() - t, code))
ths = []; t0 = time.time(); n = 0
while time.time() - t0 < dur:
    th = threading.Thread(target=one, args=(random.choice(LENS),)); th.start(); ths.append(th); n += 1
    time.sleep(random.expovariate(rate))
for th in ths: th.join()
ok = sorted(r[1] for r in res if r[2] == 200)
q = lambda p: ok[int(p * (len(ok) - 1))] if ok else float("nan")
codes = {}
for r in res: codes[r[2]] = codes.get(r[2], 0) + 1
print(f"rate {rate}/s for {dur:.0f}s: sent {n}, codes {codes}, refused {100*(n-codes.get(200,0))/n:.0f}%, "
      f"ok latency p50 {q(.5):.2f}s p90 {q(.9):.2f}s p99 {q(.99):.2f}s")
