#!/usr/bin/env node
// vexa-sandbox: a local stdio MCP server that acts as ONE test person, with that person's test bearer only.
//
// Front door (two contracts, README.md):
//   in:  MCP over stdio (newline-delimited JSON-RPC 2.0): initialize, ping, tools/list, tools/call.
//        It offers exactly the tools in tools.json, each with one more argument, `sandbox`: the path of a sandbox file.
//   out: one JSON-RPC POST per call to the brain's /mcp named in that file, with that file's test bearer (upstream.mjs).
// It reads no other credential: not the owner's connector, not Claude Code's own config, not the environment's tokens.
// The sandbox is chosen per call (several sandboxed subagents may share this one server), or by VEXA_SANDBOX_FILE.
import { createInterface } from "node:readline";
import { readFileSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { readSandbox, SandboxError } from "./sandboxfile.mjs";
import { rpc, UpstreamError, PROTOCOL } from "./upstream.mjs";

const DECLARED = JSON.parse(readFileSync(new URL("./tools.json", import.meta.url), "utf8")).tools;
export const VERSION = "0.1.0";
export const SANDBOX_ARG = {
  type: "string",
  description: "The absolute path of the sandbox file the main agent gave you (it ends in .vexa-sandbox.json). Never its contents.",
};
const SUPPORTED = new Set(["2025-06-18", "2025-03-26", "2024-11-05"]);
const INSTRUCTIONS =
  "You act as one Vexa test person, never as the person who started you. Every tool takes sandbox: the sandbox file's path " +
  "you were given. The brain sees only the test person's own space. If a call says the test token ended, stop and tell the main " +
  "agent: it makes a new token and rewrites the same file.";

export function toolsList() {
  return DECLARED.map((t) => ({
    name: t.name,
    description: t.description,
    inputSchema: {
      ...t.inputSchema,
      properties: { ...t.inputSchema.properties, sandbox: SANDBOX_ARG },
      required: [...new Set([...(t.inputSchema.required || []), ...(process.env.VEXA_SANDBOX_FILE ? [] : ["sandbox"])])],
    },
  }));
}
const OFFERED = new Set(DECLARED.map((t) => t.name));

const text = (s) => ({ content: [{ type: "text", text: s }], isError: true });

export function createServer({ fetchImpl = globalThis.fetch, cwd = process.cwd(), now = () => Date.now(), env = process.env, log = () => {} } = {}) {
  const verified = new Map();   // sandbox path -> the token it was verified with (in memory only): whoami named the file's person

  async function call(name, args) {
    if (!OFFERED.has(name)) return text(`${name} is not offered in the sandbox. Offered: ${[...OFFERED].join(", ")}.`);
    const a = args && typeof args === "object" && !Array.isArray(args) ? { ...args } : {};
    const path = typeof a.sandbox === "string" && a.sandbox ? a.sandbox : env.VEXA_SANDBOX_FILE;
    delete a.sandbox;
    let sb;
    try { sb = readSandbox(path, { cwd }); }
    catch (e) {
      if (e instanceof SandboxError) return text(`${e.message} (${e.code})`);
      throw e;
    }
    const again = `Stop and ask the main agent for a new token: it calls test_account_new with person ${sb.person} and rewrites ${path}.`;
    if (sb.expires * 1000 <= now()) return text(`The test token in this sandbox expired (test tokens last 1 h at most). ${again} (token-expired)`);
    try {
      if (verified.get(path) !== sb.token) {
        const who = await rpc(sb, "tools/call", { name: "whoami", arguments: {} }, { fetchImpl });
        const caller = who && who.structuredContent && who.structuredContent.caller;
        if (who && who.isError) return text("The brain refused whoami for this sandbox, so it can't be checked. (not-verified)");
        if (caller !== sb.person) return text("This token does not act as the sandbox's test person, so the sandbox refuses it. (not-test-person)");
        verified.set(path, sb.token);
        if (name === "whoami") { log(`whoami -> ok`); return who; }
      }
      const r = await rpc(sb, "tools/call", { name, arguments: a }, { fetchImpl });
      log(`${name} -> ${r && r.isError ? "refused" : "ok"}`);
      return r;
    } catch (e) {
      if (!(e instanceof UpstreamError)) throw e;
      log(`${name} -> ${e.code}`);
      if (e.code === "token-ended") { verified.delete(path); return text(`${e.message} ${again} (token-ended)`); }
      return text(`${e.message} (${e.code})`);
    }
  }

  async function handle(msg) {
    if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0") return { jsonrpc: "2.0", id: null, error: { code: -32600, message: "invalid request" } };
    const { id, method, params } = msg;
    if (id === undefined || id === null) return null;                     // notifications
    const ok = (result) => ({ jsonrpc: "2.0", id, result });
    if (method === "initialize") {
      const want = params && params.protocolVersion;
      return ok({ protocolVersion: SUPPORTED.has(want) ? want : PROTOCOL, capabilities: { tools: { listChanged: false } },
                  serverInfo: { name: "vexa-sandbox", version: VERSION }, instructions: INSTRUCTIONS });
    }
    if (method === "ping") return ok({});
    if (method === "tools/list") return ok({ tools: toolsList() });
    if (method === "tools/call") {
      try { return ok(await call(params && params.name, params && params.arguments)); }
      catch { return ok(text("The sandbox failed on this call. (internal)")); }
    }
    return { jsonrpc: "2.0", id, error: { code: -32601, message: `method not found: ${method}` } };
  }

  return { handle, call };
}

export function serveStdio({ input = process.stdin, output = process.stdout, ...opts } = {}) {
  const srv = createServer({ log: (s) => process.stderr.write(`vexa-sandbox: ${s}\n`), ...opts });
  const rl = createInterface({ input, crlfDelay: Infinity });
  rl.on("line", async (line) => {
    if (!line.trim()) return;
    let msg;
    try { msg = JSON.parse(line); }
    catch { output.write(JSON.stringify({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } }) + "\n"); return; }
    const answers = Array.isArray(msg) ? (await Promise.all(msg.map(srv.handle))).filter(Boolean) : await srv.handle(msg);
    if (answers && (!Array.isArray(answers) || answers.length)) output.write(JSON.stringify(answers) + "\n");
  });
  return rl;
}

const real = (p) => { try { return realpathSync(p); } catch { return p; } };
if (process.argv[1] && real(fileURLToPath(import.meta.url)) === real(process.argv[1])) serveStdio();
