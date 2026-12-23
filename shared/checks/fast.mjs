#!/usr/bin/env node
// What a pull request is checked with, in seconds. The same command runs before you push:
//
//   node shared/checks/fast.mjs                 against where your branch left origin/main
//   node shared/checks/fast.mjs --since <rev>   against another commit
//
// All parts run at once, and all of them run to the end, so one run names everything that is wrong:
//   gates          structure, boundaries, contract seals, licences (gates.mjs fast)
//   sign-off       every commit carries its author's Signed-off-by (dco-range.mjs)
//   secrets        no credential in the lines each commit adds (secret-scan.mjs)
//   changed-files  the changed files parse, and every Python name is defined (changed-files.mjs)
// Suites, stack runs and image and code scans are in gates.yml and security.yml, beside the pull request.
//
// Exit 0 when every part passed, 1 otherwise.

import { execFileSync, spawn } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const args = process.argv.slice(2);
if (args.length && !(args.length === 2 && args[0] === "--since" && args[1])) {
  console.error("usage: fast.mjs [--since <rev>]");
  process.exit(2);
}
const event = process.env.GITHUB_EVENT_NAME;
// Without a commit to compare with (a new branch's push names zeros), it is where the branch left main.
const since = args[1] && !/^0+$/.test(args[1]) ? args[1]
  : execFileSync("git", ["merge-base", "origin/main", "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim();

const PARTS = {
  gates: ["gates.mjs", "fast", "--times"],
  // In Actions the script reads the pull request's own commits from the event; a push is sign-off.yml's.
  "sign-off": event === "push" ? null : ["dco-range.mjs", ...(event ? [] : ["--head", "HEAD", "--exclude", since])],
  secrets: ["secret-scan.mjs", "--since", since],
  "changed-files": ["changed-files.mjs", "--since", since],
};

const started = performance.now();
const results = await Promise.all(Object.entries(PARTS).filter(([, cmd]) => cmd).map(([name, [script, ...rest]]) => new Promise((done) => {
  let out = "";
  const child = spawn(process.execPath, [join(ROOT, "shared", "checks", script), ...rest], { cwd: ROOT });
  child.stdout.on("data", (c) => { out += c; });
  child.stderr.on("data", (c) => { out += c; });
  child.on("error", (e) => done({ name, ok: false, out: String(e), s: 0 }));
  child.on("close", (code) => done({ name, ok: code === 0, out, s: (performance.now() - started) / 1000 }));
})));

for (const r of results.sort((a, b) => a.ok - b.ok || a.s - b.s)) console.log(`${r.ok ? "✅" : "❌"} ${r.name} (${r.s.toFixed(1)}s)\n${r.out.trimEnd()}\n`);
const red = results.filter((r) => !r.ok).map((r) => r.name);
console.log(red.length ? `❌ failed: ${red.join(", ")}` : `✅ all ${results.length} parts passed in ${((performance.now() - started) / 1000).toFixed(1)}s`);
process.exitCode = red.length ? 1 : 0;
