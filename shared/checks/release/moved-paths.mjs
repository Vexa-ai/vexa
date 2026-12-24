#!/usr/bin/env node
/**
 * moved-paths.mjs — the table that tells someone who keeps a fork where a file of an earlier version is now.
 *
 *   node shared/checks/release/moved-paths.mjs          exit 1 if the table names a place that does not exist
 *   node shared/checks/release/moved-paths.mjs write    make shared/docs/moved-paths.md again (needs the history)
 *
 * The new places come from the renames git finds commit by commit, followed until a file that exists now.
 * What git cannot see (a file split into a folder, a file that left) is in shared/checks/settings/moved-paths.json.
 * A file that neither answers for stops the writing: the table has no silent gaps.
 */
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, posix } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
export const TABLE = "shared/docs/moved-paths.md";
const HAND = "shared/checks/settings/moved-paths.json";
const FROM = [
  { ref: "c277d139f", heading: "From the 0.14 line", says: "The 0.14 line on its way to 0.15, at commit `c277d139f`: its files had their first new places then. The published `0.14` branch is older and has other paths, which this table does not follow." },
  { ref: "v0.13.1", heading: "From v0.13.1", says: "The last release before 0.15." },
];

/** The hand list's first rule that matches one of the names a file had. */
export function byHand(rules, names) {
  return rules.find((r) => names.some((name) => new RegExp(r.from).test(name)));
}

/** The place a rule names for a file: `$1` in it is what the rule's first group matched in one of the file's names. */
export function placed(rule, names) {
  const hit = names.map((name) => new RegExp(rule.from).exec(name)).find(Boolean);
  return rule.to.replace("$1", hit?.[1] ?? "$1");
}

/** The product that `path` left with, or undefined. */
export function gone(folders, path) {
  return folders.find((g) => path.startsWith(g.folder) && !(g.keep ?? []).some((k) => path.startsWith(k)));
}

/** Follows renames from `path`; `now` tells whether a path exists. Returns { to, names }: the newest existing place, every name on the way. */
export function follow(renames, path, now) {
  const seen = new Set([path]), queue = [path];
  let to;
  while (queue.length) {
    const at = queue.shift();
    for (const next of renames.get(at) ?? []) {
      if (seen.has(next)) continue;
      seen.add(next); queue.push(next);
      if (now(next)) to = next;
    }
  }
  return { to, names: [...seen] };
}

/**
 * Rows for a list of [old path, answer]: a folder whose every file got the same kind of answer takes one row.
 * `all` holds every path of the old tree, so a folder with a file that stayed is never folded.
 */
export function fold(answers, all) {
  const kids = new Map();
  for (const path of all) {
    for (let d = posix.dirname(path); d !== "."; d = posix.dirname(d)) kids.has(d) ? kids.get(d).push(path) : kids.set(d, [path]);
  }
  const same = (dir) => {
    const files = kids.get(dir);
    if (files.length < 2) return undefined;
    const got = files.map((f) => answers.get(f));
    if (got.some((a) => !a)) return undefined;
    if (got.every((a) => a.left && a.left === got[0].left)) return { left: got[0].left };
    const tail = files[0].slice(dir.length);
    if (!got[0].to?.endsWith(tail)) return undefined;
    const base = got[0].to.slice(0, -tail.length);
    return files.every((f, i) => got[i].to === base + f.slice(dir.length)) ? { to: `${base}/` } : undefined;
  };
  const rows = [], covered = [];
  for (const dir of [...kids.keys()].sort()) {
    if (covered.some((c) => dir.startsWith(c))) continue;
    const answer = same(dir);
    if (answer) { covered.push(`${dir}/`); rows.push([`${dir}/`, answer]); }
  }
  for (const [path, answer] of answers) if (!covered.some((c) => path.startsWith(c))) rows.push([path, answer]);
  return rows.sort(([a], [b]) => (a < b ? -1 : 1));
}

/** Every right side of the table that names a place, with its line. */
export function places(text) {
  return text.split("\n").flatMap((line, i) => {
    const m = /^\| `[^`]+` \| `([^`]+)` \|$/.exec(line);
    return m ? [{ line: i + 1, place: m[1] }] : [];
  });
}

/** What is wrong with the table: a place that does not exist, or no place at all. */
export function check(text, exists) {
  const found = places(text);
  if (!found.length) return [`${TABLE} names no new place: nothing was checked`];
  return found.filter((p) => !exists(p.place)).map((p) => `${TABLE}:${p.line} names ${p.place}, which does not exist: run \`node shared/checks/release/moved-paths.mjs write\``);
}

function git(...args) {
  const r = spawnSync("git", ["-c", "core.quotepath=off", ...args], { cwd: ROOT, encoding: "utf8", maxBuffer: 1 << 30 });
  if (r.status !== 0) throw new Error(`git ${args[0]}: ${r.stderr.trim()}`);
  return r.stdout.split("\n").filter(Boolean);
}

function write() {
  const { gone: folders, rules } = JSON.parse(readFileSync(join(ROOT, HAND), "utf8"));
  const now = new Set(git("ls-files"));
  const [base] = git("merge-base", FROM.at(-1).ref, "HEAD");
  const renames = new Map();
  for (const line of git("log", "--reverse", "--format=", "--name-status", "-M50%", "-l20000", "--diff-filter=R", "--no-merges", `${base}..HEAD`)) {
    const [, from, to] = line.split("\t");
    renames.set(from, [...(renames.get(from) ?? []), to]);
  }
  const used = new Set(), silent = [], parts = [];
  for (const { ref, heading, says } of FROM) {
    const all = git("ls-tree", "-r", "--name-only", ref), answers = new Map();
    for (const path of all) {
      if (now.has(path)) continue;
      const product = gone(folders, path);
      const { to, names } = follow(renames, path, (p) => now.has(p));
      const rule = product || to ? undefined : byHand(rules, names);
      if (rule) used.add(rule);
      if (!product && !to && !rule) { silent.push(`${ref}: ${names.join(" -> ")}`); continue; }
      answers.set(path, product ? { left: product.left } : to ? { to } : rule.to ? { to: placed(rule, names) } : { left: rule.left });
    }
    const rows = fold(answers, all).map(([path, a]) => `| \`${path}\` | ${a.to ? `\`${a.to}\`` : `left: ${a.left}`} |`);
    parts.push(`## ${heading}\n\n${says} A file that is not here is where it was.\n\n| Old path | New path |\n|---|---|\n${rows.join("\n")}\n`);
  }
  if (silent.length) throw new Error(`no answer for ${silent.length} files, add a rule to ${HAND}:\n  ${silent.join("\n  ")}`);
  const idle = rules.filter((r) => !used.has(r));
  if (idle.length) throw new Error(`${HAND}: rules that answer for nothing:\n  ${idle.map((r) => r.from).join("\n  ")}`);
  writeFileSync(join(ROOT, TABLE), `# Where the files are now

For someone who keeps a fork or a patch of an earlier version: the old path on the left, the new one on the right.
An old path that ends in \`/\` is a folder: every file below it kept its name and place inside it, or left with it.
A new path that ends in \`/\` beside an old file means that the file was split into that folder.

Made by \`node shared/checks/release/moved-paths.mjs write\`; do not edit it by hand.

${parts.join("\n")}`);
}

if (process.argv[1] && process.argv[1] === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === "write") write();
  const text = readFileSync(join(ROOT, TABLE), "utf8");
  const errs = check(text, (p) => existsSync(join(ROOT, p)));
  for (const e of errs) console.error(`  ✗ ${e}`);
  if (errs.length) process.exit(1);
  console.log(`  ✓ moved paths: ${places(text).length} new places, each exists`);
}
