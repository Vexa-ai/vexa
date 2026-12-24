"""shared/deploy/proofs/loadloop.py · PROOF ONLY load through the Service, reads and writes, for shared/deploy/proofs/ops.sh.
  python shared/deploy/proofs/loadloop.py <seconds> <tag>     env BRAIN_API, BRAIN_SIGNER_KEY (the stand-in signer: stand only)
Reads: /readyz, /v1/health, GET the operator's node. Writes: one batch {node with a client-chosen id, one fact}. A write that
fails or times out is retried with the SAME id: the batch is all-or-none and the id is the primary key, so a retry after a write
that did land answers 409 and is then confirmed by a GET (never written twice). Prints one JSON line: counts and confirmed ids."""
import json, sys, time, uuid
sys.path.insert(0, "/app")
from core.api.records.keys import fid, key_id
from core.tests.client import call, token
secs, tag = float(sys.argv[1]), sys.argv[2]
T = token(fid(1), 7200); OP = fid(1)
def _step():   # the API's code step (from /readyz): 12 and on take keys, older ones take ids
    try: b = call("GET", "/readyz")[1]; return int(b.get("code_step", 0)) if isinstance(b, dict) else 0
    except Exception: return 0
KEYED = _step() >= 12
r = {"reads_ok": 0, "reads_fail": 0, "writes_ok": 0, "write_attempts_fail": 0, "retries_409_confirmed": 0, "gave_up": 0, "confirmed": [], "errors": {}}
def err(k): r["errors"][k] = r["errors"].get(k, 0) + 1
end = time.time() + secs; i = 0
while time.time() < end:
    for p in ("/readyz", "/v1/health", "/v1/node/" + OP):
        try:
            st, _ = call("GET", p, tok=T); ok = st == 200
        except Exception as e: ok = False; err(type(e).__name__)
        r["reads_ok" if ok else "reads_fail"] += 1
    i += 1; body = json.dumps({"kind": "loadprobe", "tag": tag, "i": i})
    if KEYED:   # step 12 on: a client names no id; the node's id is derived from the caller and a key (core_key_id), known ahead
        k = "load:%s:%d:%s" % (tag, i, uuid.uuid4().hex); nid = key_id(OP, k); first = {"op": "node", "key": k, "body": body, "as": "n"}
    else:
        nid = str(uuid.uuid4()); first = {"op": "node", "id": nid, "body": body}
    ops = [first, {"op": "fact", "node": nid, "body": {"kind": "loadprobe", "i": i}, "source": "loadloop:" + tag}]
    for attempt in range(30):
        if attempt and KEYED:   # a retry after a write that may have landed: look first, never send it twice
            g, _ = call("GET", "/v1/node/" + nid, tok=T)
            if g == 200: r["retries_409_confirmed"] += 1; r["confirmed"].append(nid); break
        try: st, b = call("POST", "/v1/batch", {"ops": ops}, tok=T)
        except Exception as e: st = None; err(type(e).__name__)
        if st == 200: r["writes_ok"] += 1; r["confirmed"].append(nid); break
        if st == 409:
            g, _ = call("GET", "/v1/node/" + nid, tok=T)
            if g == 200: r["retries_409_confirmed"] += 1; r["confirmed"].append(nid); break
        r["write_attempts_fail"] += 1; err("http_%s" % st); time.sleep(0.3)
    else: r["gave_up"] += 1
    time.sleep(0.02)
print(json.dumps(r))
