#!/usr/bin/env node
// What an install downloads is held to the bytes a lock file names: every entry an npm, pnpm or uv lock takes
// from elsewhere carries its hash; a lock kept apart from its package.json (APART) names what that package.json
// asks for; a Dockerfile or workflow installs npm and pnpm packages from the lock (`npm ci`,
// `pnpm install --frozen-lockfile`); an image's apt follows no redirect, and on the playwright and CUDA bases
// takes its package lists over https; and a tracked lock, Dockerfile or workflow missing from the tree is named.
// Other installers (pip, apt versions, curl) are not read.
//
//   node shared/checks/tree/lock-files.mjs [<folder of the tree>]
//
// npm installs a lock entry that has no `integrity` without a word, whatever bytes arrive.

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** npm: the entries of a package-lock.json that come from elsewhere and have no hash. */
export function npmLock(text) {
  const lock = JSON.parse(text);
  if (!lock.packages) return ["it has no `packages`: made by an npm older than 7"];
  return Object.entries(lock.packages)
    .filter(([at, p]) => at.includes("node_modules/") && !p.link && !p.inBundle && !/^sha512-/.test(p.integrity ?? ""))
    .map(([at, p]) => `${at}@${p.version} has no sha512 integrity`);
}

/** pnpm: the same for pnpm-lock.yaml, whose entries hold `resolution: {integrity: …}` on one line. */
export function pnpmLock(text) {
  return text.split("\n").map((line, i) => [line, i + 1])
    .filter(([line]) => /^\s+resolution:/.test(line) && !/\bintegrity: sha512-/.test(line))
    .map(([line, n]) => `line ${n}: ${line.trim()} has no sha512 integrity`);
}

/** uv: every file of a uv.lock that has an address has a hash. */
export function uvLock(text) {
  return text.split("\n").map((line, i) => [line, i + 1])
    .filter(([line]) => /\{ url = "/.test(line) && !/\bhash = "sha256:[0-9a-f]{64}"/.test(line))
    .map(([line, n]) => `line ${n}: ${line.trim().slice(0, 100)} has no sha256 hash`);
}

/** A Dockerfile, script or workflow: the installs that choose versions instead of taking the lock's. */
export function looseInstalls(text) {
  return text.split("\n").map((line, i) => [line.replace(/^\s*(#|\/\/).*/, ""), i + 1])
    .filter(([line]) => /\bnpm (install|i)\b(?! -g)/.test(line)
      || (/\bpnpm install\b/.test(line) && !/--frozen-lockfile(\s|$|")/.test(line)))
    .map(([line, n]) => `line ${n}: ${line.trim()}: use \`npm ci\` or \`pnpm install --frozen-lockfile\``);
}

/** The apt calls that would follow a redirect: the apt of an older base installs what a redirect hands it (CVE-2026-109518). */
export function aptRedirects(text) {
  return text.split("\n").map((line, i) => [line.replace(/^\s*#.*/, ""), i + 1])
    .filter(([line]) => (line.match(/\bapt(-get)? /g) ?? []).length !== (line.match(/\bapt-get ((update|upgrade|install) -o Acquire::http::AllowRedirect=false\b|clean\b)/g) ?? []).length)
    .map(([line, n]) => `line ${n}: ${line.trim()}: use \`apt-get <what> -o Acquire::http::AllowRedirect=false …\``);
}

/** The stages on a base whose own GnuPG is old (CVE-2025-68973) that fetch their first package lists over http. */
export function aptOverHttp(text) {
  return text.replace(/^\s*#.*\n/gm, "").replace(/\\\n/g, " ").split(/^(?=FROM )/m)
    .filter((stage) => /^FROM (--\S+ )?(mcr\.microsoft\.com\/playwright|nvidia\/cuda):/.test(stage) && /\bapt-get update\b/.test(stage))
    .filter((stage) => !/\bsed -i 's\|http:\/\/\|https:\/\/\|' \/etc\/apt\/sources\.list/.test(stage.slice(0, stage.search(/\bapt-get update\b/))))
    .map((stage) => `${stage.split("\n")[0]}: take the package lists over https: sed -i 's|http://|https://|' /etc/apt/sources.list… before the first \`apt-get update\``);
}

/** A lock kept beside another folder's package.json must still name what that package.json asks for. */
export function lockOf(manifest, lock) {
  const [want, have] = [JSON.parse(manifest), JSON.parse(lock).packages?.[""] ?? {}];
  return ["dependencies", "devDependencies"].filter((k) => JSON.stringify(want[k] ?? {}) !== JSON.stringify(have[k] ?? {}))
    .map((k) => `its ${k} are not those of the package.json it locks`);
}

/** Locks that do not lie beside their package.json. */
export const APART = { "meetings/bot/modules/join/debug/package-lock.json": "meetings/bot/modules/join/package.json" };

export function check(root) {
  const files = execFileSync("git", ["-C", root, "ls-files", "-z"], { encoding: "utf8", maxBuffer: 1 << 28 }).split("\0").filter(Boolean);
  const wrong = [];
  let locks = 0;
  for (const f of files) {
    const name = basename(f);
    const read = { "package-lock.json": npmLock, "pnpm-lock.yaml": pnpmLock, "uv.lock": uvLock }[name]
      ?? (/^Dockerfile(\.(?!dockerignore)[\w-]+)?$/.test(name) || f.startsWith(".github/workflows/") ? looseInstalls : null);
    if (!read) continue;
    if (!existsSync(join(root, f))) { wrong.push(`${f}: tracked, but not in the tree, so nothing here could read it`); continue; }
    if (read !== looseInstalls) locks++;
    const text = readFileSync(join(root, f), "utf8");
    wrong.push(...read(text).map((w) => `${f}: ${w}`));
    if (name.startsWith("Dockerfile")) wrong.push(...[...aptRedirects(text), ...aptOverHttp(text)].map((w) => `${f}: ${w}`));
    if (APART[f]) wrong.push(...lockOf(readFileSync(join(root, APART[f]), "utf8"), text).map((w) => `${f}: ${w}`));
  }
  return { locks, wrong };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { locks, wrong } = check(process.argv[2] ?? join(dirname(fileURLToPath(import.meta.url)), "..", "..", ".."));
  for (const w of wrong.slice(0, 40)) console.error(`  ✗ ${w}`);
  if (wrong.length > 40) console.error(`  … and ${wrong.length - 40} more`);
  if (!wrong.length) console.log(`  ✓ ${locks} lock files: every downloaded package has its hash, and every install takes the lock's versions`);
  process.exitCode = wrong.length ? 1 : 0;
}
