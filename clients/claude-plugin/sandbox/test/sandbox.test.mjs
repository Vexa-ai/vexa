// vexa-sandbox against the /mcp double: no brain, no network beyond 127.0.0.1. Run: node --test test/*.test.mjs
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, chmodSync, symlinkSync, rmSync, realpathSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { startDouble } from "./double.mjs";
import { checkContract } from "./contract.mjs";
import { readSandbox, SandboxError } from "../src/sandboxfile.mjs";
import { createServer, toolsList } from "../src/server.mjs";

const TEST_P = "11111111-2222-4333-8444-555555555555";
const OWNER_P = "99999999-8888-4777-8666-555555555555";
const TEST_T = "vxa.test-bearer-AAAAAAAAAAAAAAAAAAAA";
const OWNER_T = "vxa.owner-bearer-BBBBBBBBBBBBBBBBBBB";
const ENDED_T = "vxa.ended-bearer-CCCCCCCCCCCCCCCCCCC";
let dbl, scratch, project;
const soon = () => Math.floor(Date.now() / 1000) + 3600;

function sandboxFile(name, d, mode = 0o600) {
  const p = join(scratch, name + ".vexa-sandbox.json");
  writeFileSync(p, JSON.stringify({ v: 1, mcp: dbl.url, person: TEST_P, token: TEST_T, expires: soon(), ...d }));
  chmodSync(p, mode);
  return p;
}
const err = (r) => (assert.equal(r.isError, true), r.content[0].text);

before(async () => {
  dbl = await startDouble({ [TEST_T]: { person: TEST_P, test: true }, [OWNER_T]: { person: OWNER_P, test: false }, [ENDED_T]: { person: TEST_P, test: true, ended: true } });
  scratch = realpathSync(mkdtempSync(join(tmpdir(), "sbx-scratch-")));
  chmodSync(scratch, 0o700);
  project = realpathSync(mkdtempSync(join(tmpdir(), "sbx-project-")));
  mkdirSync(join(project, ".git"));
});
after(async () => { await dbl.close(); rmSync(scratch, { recursive: true, force: true }); rmSync(project, { recursive: true, force: true }); });

test("the sandbox file: a good one reads; each broken rule is refused with its code", () => {
  const good = sandboxFile("good");
  assert.equal(readSandbox(good, { cwd: project }).person, TEST_P);
  const code = (fn) => { try { fn(); return "read"; } catch (e) { assert.ok(e instanceof SandboxError); return e.code; } };
  assert.equal(code(() => readSandbox(sandboxFile("wide", {}, 0o644), { cwd: project })), "bad-mode");
  const ln = join(scratch, "ln.vexa-sandbox.json"); symlinkSync(good, ln);
  assert.equal(code(() => readSandbox(ln, { cwd: project })), "bad-file");
  const inRepo = join(project, "x.vexa-sandbox.json"); writeFileSync(inRepo, "{}"); chmodSync(inRepo, 0o600);
  assert.equal(code(() => readSandbox(inRepo, { cwd: "/" })), "in-repo");
  assert.equal(code(() => readSandbox(good, { cwd: scratch })), "in-working-folder");
  assert.equal(code(() => readSandbox(join(scratch, "x.token"), { cwd: project })), "bad-path");
  assert.equal(code(() => readSandbox("rel/x.vexa-sandbox.json", { cwd: project })), "bad-path");
  assert.equal(code(() => readSandbox(join(scratch, "gone.vexa-sandbox.json"), { cwd: project })), "missing");
  assert.equal(code(() => readSandbox(sandboxFile("remote", { mcp: "http://brain.example/mcp" }), { cwd: project })), "bad-content");
  assert.equal(code(() => readSandbox(sandboxFile("notmcp", { mcp: "https://brain.example/v1" }), { cwd: project })), "bad-content");
  assert.equal(code(() => readSandbox(sandboxFile("tok", { token: "Bearer abc" }), { cwd: project })), "bad-content");
  const open = realpathSync(mkdtempSync(join(tmpdir(), "sbx-open-"))); chmodSync(open, 0o777);
  const f = join(open, "o.vexa-sandbox.json"); writeFileSync(f, "{}"); chmodSync(f, 0o600);
  assert.equal(code(() => readSandbox(f, { cwd: project })), "bad-folder");
  rmSync(open, { recursive: true, force: true });
});

test("tools/list is the declared list, each tool takes sandbox, and the P126 tools are not offered", () => {
  const names = toolsList().map((t) => t.name);
  assert.deepEqual(names, ["whoami", "search", "get_node", "walk", "count", "put_node", "edit_fields", "put_link", "add_fact", "batch", "report_friction"]);
  for (const t of toolsList()) { assert.ok(t.inputSchema.properties.sandbox); assert.ok(t.inputSchema.required.includes("sandbox")); }
});

test("a call goes to /mcp as the test person, with the test bearer only, and without the sandbox argument", async () => {
  const s = createServer({ cwd: project, env: { VEXA_API_KEY: "owner-key-from-env", ANTHROPIC_API_KEY: "x" } });
  const path = sandboxFile("call");
  const n0 = dbl.seen.length;
  const r = await s.call("search", { q: "hello", sandbox: path });
  assert.equal(r.isError, false);
  assert.deepEqual(r.structuredContent, { tool: "search", arguments: { q: "hello" }, as: TEST_P });
  const sent = dbl.seen.slice(n0);
  assert.equal(sent.length, 2);                                     // whoami (the check), then the call
  assert.equal(JSON.parse(sent[0].body).params.name, "whoami");
  for (const q of sent) {
    assert.equal(q.headers.authorization, `Bearer ${TEST_T}`);
    assert.equal(q.headers.cookie, undefined);
    assert.ok(!q.body.includes("owner-key-from-env") && !JSON.stringify(q.headers).includes("owner-key-from-env"));
  }
  await s.call("get_node", { id: TEST_P, sandbox: path });
  assert.equal(dbl.seen.length, n0 + 3);                            // checked once per token, not per call
});

test("a tool not declared is refused here, and /mcp never sees it", async () => {
  const s = createServer({ cwd: project, env: {} });
  const n0 = dbl.seen.length;
  assert.match(err(await s.call("test_account_new", { sandbox: sandboxFile("mint") })), /not offered/);
  assert.match(err(await s.call("erase", { sandbox: sandboxFile("erase") })), /not offered/);
  assert.equal(dbl.seen.length, n0);
});

test("an expired token is answered locally with what the main agent does next", async () => {
  const s = createServer({ cwd: project, env: {} });
  const path = sandboxFile("old", { expires: Math.floor(Date.now() / 1000) - 1 });
  const n0 = dbl.seen.length;
  const t = err(await s.call("search", { q: "x", sandbox: path }));
  assert.match(t, /expired/); assert.match(t, /test_account_new with person/); assert.ok(t.includes(path)); assert.match(t, /token-expired/);
  assert.equal(dbl.seen.length, n0);
});

test("a token /mcp ended (401) is answered with what the main agent does next", async () => {
  const s = createServer({ cwd: project, env: {} });
  const t = err(await s.call("search", { q: "x", sandbox: sandboxFile("ended", { token: ENDED_T }) }));
  assert.match(t, /token-ended/); assert.match(t, /test_account_new with person/);
  assert.ok(!t.includes(ENDED_T));
});

test("an owner's token written by mistake is refused: whoami does not name the file's test person", async () => {
  const s = createServer({ cwd: project, env: {} });
  const n0 = dbl.seen.length;
  assert.match(err(await s.call("search", { q: "x", sandbox: sandboxFile("owner", { token: OWNER_T }) })), /not-test-person/);
  assert.equal(dbl.seen.length, n0 + 1);                            // only the whoami check went out
});

test("the stdio server: initialize, tools/list, tools/call; the token never reaches stdout or stderr", async () => {
  const path = sandboxFile("stdio");
  const srv = spawn(process.execPath, [fileURLToPath(new URL("../src/server.mjs", import.meta.url))], { cwd: project, env: { PATH: process.env.PATH } });
  let out = "", errOut = "";
  srv.stdout.on("data", (c) => (out += c)); srv.stderr.on("data", (c) => (errOut += c));
  const lines = [
    { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "0" } } },
    { jsonrpc: "2.0", method: "notifications/initialized" },
    { jsonrpc: "2.0", id: 2, method: "tools/list" },
    { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "whoami", arguments: { sandbox: path } } },
    { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "put_node", arguments: { body: { kind: "Note" }, sandbox: path } } },
  ];
  for (const l of lines) srv.stdin.write(JSON.stringify(l) + "\n");
  const want = 4;
  await new Promise((res, rej) => {
    const t = setTimeout(() => rej(new Error("no answers: " + out + errOut)), 5000);
    srv.stdout.on("data", () => { if (out.trim().split("\n").length >= want) { clearTimeout(t); res(); } });
  });
  srv.stdin.end(); srv.kill();
  const ans = Object.fromEntries(out.trim().split("\n").map((l) => JSON.parse(l)).map((m) => [m.id, m]));
  assert.equal(ans[1].result.serverInfo.name, "vexa-sandbox");
  assert.equal(ans[2].result.tools.length, 11);
  assert.equal(ans[3].result.structuredContent.caller, TEST_P);
  assert.equal(ans[4].result.structuredContent.as, TEST_P);
  assert.ok(!out.includes(TEST_T) && !errOut.includes(TEST_T));
});

test("contract: the double passes C1-C4 (the same check runs against a real /mcp)", async () => {
  const fails = await checkContract(readSandbox(sandboxFile("contract"), { cwd: project }));
  assert.deepEqual(fails, []);
});
