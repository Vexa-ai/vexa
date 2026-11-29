#!/usr/bin/env node
/** vexa-sandbox isolation (P2): the server is a brick with one contract on each side and nothing else.
 *  - src/ imports only node's own fs, path, os, readline and url, and its own files: no dependency, no child_process, no net
 *    besides the global fetch to the sandbox file's /mcp.
 *  - src/ reads one environment variable, VEXA_SANDBOX_FILE, and names no other credential store (the owner's connector,
 *    ~/.claude.json, the keychain, .credentials): the sandbox reads the test bearer only.
 *  - package.json declares no dependencies. */
import { readdirSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const ALLOWED = new Set(["node:fs", "node:path", "node:os", "node:readline", "node:url"]);
const FORBIDDEN = [/\.claude\.json/, /keychain/i, /\.credentials/, /CLAUDE_CODE_OAUTH/, /security find-/, /\bchild_process\b/, /node:net\b/, /node:http\b/];
const bad = [];
for (const f of readdirSync(join(ROOT, "src")).filter((n) => n.endsWith(".mjs"))) {
  const src = readFileSync(join(ROOT, "src", f), "utf8");
  for (const m of src.matchAll(/^\s*import\s[^"']*["']([^"']+)["']/gm)) {
    const spec = m[1];
    if (!spec.startsWith("./") && !ALLOWED.has(spec)) bad.push(`src/${f} imports ${spec}`);
  }
  if (/\bimport\s*\(/.test(src)) bad.push(`src/${f} has a dynamic import`);
  if (/\brequire\s*\(/.test(src)) bad.push(`src/${f} calls require`);
  for (const r of FORBIDDEN) if (r.test(src)) bad.push(`src/${f} names ${r}`);
  for (const m of src.matchAll(/env\.([A-Za-z_][A-Za-z0-9_]*)|env\[/g)) if (m[1] !== "VEXA_SANDBOX_FILE") bad.push(`src/${f} reads env ${m[0]}`);
}
const pkg = JSON.parse(readFileSync(join(ROOT, "package.json"), "utf8"));
for (const k of ["dependencies", "devDependencies", "optionalDependencies", "peerDependencies"]) {
  if (pkg[k] && Object.keys(pkg[k]).length) bad.push(`package.json declares ${k}`);
}
if (bad.length) { console.error("❌ VEXA-SANDBOX ISOLATION VIOLATION:\n  " + bad.join("\n  ")); process.exit(1); }
console.log("✅ vexa-sandbox isolation verified — node built-ins only, no dependencies, one env var, no owner credential named");
