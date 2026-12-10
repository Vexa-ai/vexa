#!/usr/bin/env python3
"""timeline_wavs — one full-length WAV per speaker over ONE shared timeline, for local-Chromium
speakers (``--use-file-for-fake-audio-capture=<wav>%noloop``). Turns alternate between speakers with
a pause between them (no overlap), a low noise floor everywhere else (digital zeros get DTX-gated),
and the authored timeline goes to truth.jsonl (WAV-local offsets; a speaker's t0 file maps them).

  python3 timeline_wavs.py --cache ~/vexa-test-rig/cache --speakers A:Anna,B:Boris \\
      --leadin 40 --duration 600 --gap 1.5 --out runs/meet1-wavs
"""
import argparse, base64, json, os, random, struct, wave

ap = argparse.ArgumentParser()
ap.add_argument("--cache", required=True)
ap.add_argument("--speakers", required=True, help="KEY:Name,KEY:Name")
ap.add_argument("--leadin", type=float, default=40.0)
ap.add_argument("--duration", type=float, default=600.0)
ap.add_argument("--gap", type=float, default=1.5)
ap.add_argument("--max-turn", type=float, default=25.0)
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--out", required=True)
a = ap.parse_args()
random.seed(a.seed)
RATE = 16000

def pcm(b64):
    # TTS clips carry a streaming header (data size 0x7fff0000): read the 16 kHz mono s16 data chunk to its end.
    raw = base64.b64decode(b64)
    i = raw.index(b"data") + 8
    body = raw[i:i + (len(raw) - i) // 2 * 2]
    return list(struct.unpack(f"<{len(body) // 2}h", body))

spk = [s.split(":") for s in a.speakers.split(",")]
clips = {k: [c for c in json.load(open(os.path.join(a.cache, f"{k}.json"))) if float(c["durSec"]) <= a.max_turn] for k, _ in spk}
total = int((a.leadin + a.duration + 10) * RATE)
tracks = {k: [random.randint(-6, 6) for _ in range(total)] for k, _ in spk}  # noise floor ~ -75 dBFS
os.makedirs(a.out, exist_ok=True)
truth = open(os.path.join(a.out, "truth.jsonl"), "w")
t, i = a.leadin, 0
while t < a.leadin + a.duration:
    k, name = spk[i % len(spk)]
    c = random.choice(clips[k])
    s = pcm(c["b64"])
    o = int(t * RATE)
    if o + len(s) >= total:
        break
    tracks[k][o:o + len(s)] = s
    truth.write(json.dumps({"speaker": name, "key": k, "start": round(t, 3), "end": round(t + len(s) / RATE, 3), "text": c["text"]}) + "\n")
    t += len(s) / RATE + max(0.6, random.gauss(a.gap, 0.4))
    i += 1
for k, name in spk:
    w = wave.open(os.path.join(a.out, f"{name}.wav"), "wb")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
    w.writeframes(struct.pack(f"<{total}h", *tracks[k]))
    w.close()
print(f"{i} turns, {t - a.leadin:.0f}s of conversation after {a.leadin:.0f}s lead-in → {a.out}")
