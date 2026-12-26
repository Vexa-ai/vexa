#!/usr/bin/env node
// Runs the list in `parts`: what `check`, `make check` and the pull request's workflow call.
//
//   node shared/checks/fast.mjs [fast|full] [<name>] [--since <commit>]
//
// The fast parts run at once, and all of them run to the end, so one run names everything that is
// wrong. Exit 0 when every part passed, 1 when one failed, 2 when the call names nothing to run or
// there is no commit to compare with; then no part has started.

import { execFileSync, spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..", "..");
const usage = (why) => { console.error(`${why}\nusage: shared/checks/check [fast|full] [<name>] [--since <commit>]`); process.exit(2); };

const words = process.argv.slice(2);
let given;
const at = words.indexOf("--since");
if (at !== -1) {
  given = words[at + 1];
  if (!given) usage("--since needs a commit");
  words.splice(at, 2);
}
const when = ["fast", "full"].includes(words[0]) ? words.shift() : "fast";
const prefix = words.shift() ?? "";
if (words.length || prefix.startsWith("-")) usage(`not understood: ${[prefix, ...words].join(" ")}`);

const event = process.env.GITHUB_EVENT_NAME;
let since;
// Without a commit to compare with (a new branch's push names zeros), it is where the branch left main.
const mergeBase = () => {
  try { return execFileSync("git", ["merge-base", "origin/main", "HEAD"], { cwd: ROOT, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim(); }
  catch (e) {
    const said = String(e.stderr || e.message || "").trim().split("\n").pop();
    return usage(`no commit to compare with: git merge-base origin/main HEAD failed (${said}). Fetch origin/main, or name a commit with --since <commit>`);
  }
};
const sinceCommit = () => (since ??= given && !/^0+$/.test(given) ? given : mergeBase());
const FILL = {
  "{since}": () => [sinceCommit()],
  // In Actions the script reads the pull request's own commits from the event.
  "{commits}": () => (event ? [] : ["--head", "HEAD", "--exclude", sinceCommit()]),
};

const parts = readFileSync(join(HERE, "parts"), "utf8").split("\n")
  .filter((line) => line.trim() && !line.startsWith("#"))
  .map((line) => { const [name, on, command] = line.split("|").map((x) => x.trim()); return { name, on, command }; })
  .filter((p) => (p.on === "fast" || when === "full") && p.name.startsWith(prefix))
  // A push's sign-off is checked by sign-off.yml.
  .filter((p) => !(event === "push" && p.command.includes("{commits}")));
if (!parts.length) usage(`no part of \`parts\` begins with "${prefix}"`);
// Every command is filled in before the first one starts, so a call that cannot be run starts none.
for (const p of parts) p.argv = p.command.split(/\s+/).flatMap((w) => (FILL[w] ? FILL[w]() : [w]));

const started = performance.now();
const run = ({ name, argv }) => new Promise((done) => {
  const t = performance.now();
  const [bin, ...rest] = argv;
  let out = "";
  const child = spawn(bin === "node" ? process.execPath : bin, rest, { cwd: ROOT });
  child.stdout.on("data", (c) => { out += c; });
  child.stderr.on("data", (c) => { out += c; });
  child.on("error", (e) => done({ name, ok: false, out: String(e), s: 0 }));
  child.on("close", (code) => done({ name, ok: code === 0, out, s: (performance.now() - t) / 1000 }));
});
const results = await Promise.all(parts.filter((p) => p.on === "fast").map(run));
for (const p of parts.filter((x) => x.on === "full")) results.push(await run(p));

for (const r of results.sort((a, b) => a.ok - b.ok || a.s - b.s)) console.log(`${r.ok ? "✅" : "❌"} ${r.name} (${r.s.toFixed(1)}s)\n${r.out.trimEnd()}\n`);
const red = results.filter((r) => !r.ok).map((r) => r.name);
const took = ((performance.now() - started) / 1000).toFixed(1);
console.log(red.length ? `❌ failed: ${red.join(", ")}`
  : prefix ? `ran only ${results.map((r) => r.name).join(", ")}: green in ${took}s, which is not the whole check`
  : `✅ all ${results.length} parts passed in ${took}s`);
process.exitCode = red.length ? 1 : 0;
