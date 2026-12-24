// The probe and the fast check, each run as a user runs it.
//
// journey.sh runs against a gateway served here: the probe's meeting has already failed with a
// reason, so the journey reaches S7's stop of an ended meeting at once. The stream of calls answers
// with a line that is not JSON beside the probe's own event, and in one run first with a cut body.
// fast.mjs runs from a copy of itself in a fresh repository that has no origin/main.
//
// Run: node --test shared/checks/tests/probe-and-fast.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createServer } from "node:http";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "./test-tree.mjs";

guardTree();

const CHECKS = join(dirname(fileURLToPath(import.meta.url)), "..");
const NATIVE = "aaa-prb-test-bot";

// A gateway whose DELETE /bots answers `stop` ({ code, body }); with `cut`, the first answer of the
// stream of calls is shorter than its length; with `refuse`, the spawn is refused and no meeting is made.
function gateway(stop, cut, refuse) {
  let linkCalls = 0;
  const server = createServer((req, res) => {
    const send = (code, body) => { res.writeHead(code, { "Content-Type": "application/json" }); res.end(JSON.stringify(body)); };
    const path = req.url.split("?")[0];
    if (path === "/health") return send(200, { status: "ok" });
    if (req.method === "GET" && path === "/meetings")
      return send(200, { meetings: refuse ? [] : [{ native_meeting_id: NATIVE, status: "failed", id: 1, data: { completion_reason: "join_failure", failure_stage: "joining" } }] });
    if (req.method === "POST" && path === "/bots") return refuse ? send(403, { detail: "bot limit reached" }) : send(201, { id: 1 });
    if (path.startsWith("/transcripts/")) return send(200, { segments: [] });
    if (req.method === "DELETE" && path.startsWith("/bots/")) return send(stop.code, stop.body);
    if (path === "/link/events") {
      linkCalls += 1;
      if (cut && linkCalls === 1) {   // a body shorter than its length: the reader gets an IncompleteRead
        res.writeHead(200, { "Content-Type": "text/plain", "Content-Length": "100" });
        res.write("cursor 0\n");
        return setTimeout(() => res.socket.destroy(), 50);
      }
      const event = JSON.stringify({ event: "status", status: "failed", meeting: { native_id: NATIVE } });
      return setTimeout(() => { res.writeHead(200, { "Content-Type": "text/plain" }); res.end(`not json\n${event}\ncursor ${linkCalls}\n`); }, linkCalls <= 2 ? 0 : 1000);
    }
    send(404, { detail: "Not Found" });
  });
  return new Promise((ready) => server.listen(0, "127.0.0.1", () => ready(server)));
}

async function probe(stop, cut = false, refuse = false) {
  const server = await gateway(stop, cut, refuse);
  try {
    const child = spawn("bash", [join(CHECKS, "probe", "journey.sh")], {
      env: { ...process.env, GATEWAY_URL: `http://127.0.0.1:${server.address().port}`, VEXA_API_KEY: "test-key",
        PROBE_MODE: "real", PROBE_NATIVE_ID: NATIVE, PROBE_BOOT_TIMEOUT: "5", PROBE_SETTLE_TIMEOUT: "5" },
    });
    let out = "";
    child.stdout.on("data", (c) => { out += c; });
    child.stderr.on("data", (c) => { out += c; });
    await new Promise((done) => child.on("close", done));
    return out;
  } finally {
    server.close();
    server.closeAllConnections();
  }
}

const verdict = (out, stage) => (out.match(new RegExp(`^  (GREEN|RED)\\s+${stage}\\b`, "m")) || [])[1];
const actual = (out, stage) => (out.split(`━━ ${stage} ━━`)[1] || "").match(/Actual:\s+(.*)/)?.[1];

test("probe: the stop of the probe's ended meeting is green only on a 2xx; the stream of calls is followed past a line that is not JSON and past a cut answer", async () => {
  const [refused, answered] = await Promise.all([
    probe({ code: 404, body: { detail: "No active meeting found" } }),
    probe({ code: 200, body: { status: "already_stopped" } }, true),
  ]);
  assert.equal(verdict(refused, "S7 stop"), "RED", refused);
  assert.equal(verdict(answered, "S7 stop"), "GREEN", answered);
  // A line that is not JSON is passed over, and the probe's own event beside it is read.
  assert.equal(verdict(refused, "S6 live-view"), "GREEN", refused);
  // A cut answer is recorded as one that was not 200, and the events after it are still read.
  assert.match(actual(answered, "S6 live-view"), /^missing: \d+ answer\(s\), [1-9]\d* event\(s\) of aaa-prb-test-bot; not 200: IncompleteRead; states: failed/, answered);
});

test("probe: when no meeting was made, the stop is green on the route's own 404 and red on a missing route", async () => {
  const [own, missing] = await Promise.all([
    probe({ code: 404, body: { detail: "No active meeting found" } }, false, true),
    probe({ code: 404, body: { detail: "Not Found" } }, false, true),
  ]);
  assert.equal(verdict(own, "S1 spawn"), "RED", own);
  assert.equal(verdict(own, "S7 stop"), "GREEN", own);
  assert.match(own, /Expected: no meeting was made/, own);
  assert.equal(verdict(missing, "S7 stop"), "RED", missing);
  assert.match(missing, /RED — DELETE \/bots → no such route/, missing);
});

test("fast check: a checkout with no origin/main gets the usage line with git's reason, and starts no part", async () => {
  const dir = mkdtempSync(join(tmpdir(), "fast-since-"));
  try {
    mkdirSync(join(dir, "shared", "checks"), { recursive: true });
    copyFileSync(join(CHECKS, "fast.mjs"), join(dir, "shared", "checks", "fast.mjs"));
    // The first part would leave a file behind a second after it started; the second cannot be filled in.
    writeFileSync(join(dir, "shared", "checks", "parts"),
      'early | fast | node -e setTimeout(()=>require("fs").writeFileSync("started",""),1000)\nsince | fast | node -e 0 {since}\n');
    const git = (...args) => spawnSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.test", ...args], { cwd: dir, encoding: "utf8" });
    git("init", "-q"); git("add", "-A"); git("commit", "-qm", "base");
    const r = spawnSync(process.execPath, [join(dir, "shared", "checks", "fast.mjs")], { cwd: dir, encoding: "utf8" });
    assert.equal(r.status, 2, `${r.stdout}\n${r.stderr}`);
    assert.match(r.stderr, /no commit to compare with: git merge-base origin\/main HEAD failed \(fatal: [^)]+\)\..*--since <commit>\nusage: shared\/checks\/check /, r.stderr);
    assert.doesNotMatch(r.stderr, /\n\s+at /, r.stderr);
    await new Promise((later) => setTimeout(later, 2000));
    assert.equal(existsSync(join(dir, "started")), false, "a part was started before the call was refused");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
