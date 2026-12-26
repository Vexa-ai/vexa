#!/usr/bin/env node
/**
 * product-version.mjs — the product's version is written in one file, VERSION, and everywhere
 * else only where `node shared/checks/release/version.mjs set` writes it.
 *
 *   node shared/checks/release/product-version.mjs                exit 1 on a finding
 *   node shared/checks/release/product-version.mjs --root <dir>   check another checkout
 *
 * TWO RULES
 *   1. Every surface shared/checks/release/version.mjs lists reads what VERSION reads.
 *   2. A version DECLARED anywhere else fails, even when it is the right number today: the next
 *      release would leave it behind. DECLARATIONS below are the shapes that state "this is version
 *      X": a package manifest, a chart, a `version=` in code, a Vexa image tag, and a name or title
 *      with a number after it.
 *
 * Prose that names an old release ("a bot older than v0.13.2 …") is a fact about when something
 * changed, not a declaration, and is not looked at. Neither are lock files, frozen release records,
 * contract folders, tests, evals and fixtures, whose versions are other people's or invented, nor a
 * folder holding a `.gateignore`.
 *
 * ALLOWED PLACES — shared/checks/settings/product-version.allow.json maps a file, or a folder ending in "/", to the
 * reason it states a version of its own. An entry that excuses nothing fails: remove it.
 */
import { lstatSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { SURFACES, checkVersions, sourceVersion } from "./version.mjs";
import { trackedFiles } from "./pinned-images.mjs";

const DEFAULT_ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
export const ALLOW_PATH = "shared/checks/settings/product-version.allow.json";

const NOT_READ = [
  /(^|\/)(uv\.lock|pnpm-lock\.yaml|package-lock\.json)$/,
  /^shared\/docs\/releases\//,
  // The gateway's conformance package sits under tests/ but is a package: only its own test folders are not read.
  /^(?!meetings\/gateway\/tests\/conformance\/(?!(.*\/)?(contracts|golden|goldens|fixtures|tests|__tests__|eval)\/)).*(^|\/)(contracts|golden|goldens|fixtures|tests|__tests__|eval)\//,
  /\.test\.[cm]?[jt]sx?$|_test\.py$|(^|\/)test_[^/]*$/,
];

// Each shape: the files it is looked for in, and a pattern whose group 1 is the version.
const DECLARATIONS = [
  { shape: "Python project", files: /(^|\/)pyproject\.toml$/, re: /^version\s*=\s*["']([^"']+)["']/ },
  { shape: "package manifest", files: /(^|\/)(package|server|manifest|plugin|marketplace)\.json$/, re: /^ {1,4}"version":\s*"([^"]+)"/ },
  { shape: "Helm chart", files: /(^|\/)Chart\.yaml$/, re: /^(?:version|appVersion):\s*["']?([^"'\s]+)/ },
  { shape: "version in code", files: /\.(py|[cm]?[jt]sx?)$/, re: /(?:\b(?:version|VERSION|__version__)\s*[=:]\s*|["']version["']\s*:\s*)["'](v?\d+\.\d+[^"']*)["']/ },
  { shape: "Vexa image tag", files: /./, re: /(?:vexaai\/[\w.-]+:|\bIMAGE_TAG\s*[=:]\s*(?:\$\{IMAGE_TAG:-)?|\bimageTag\s*[=:]\s*|^\s*tag:\s*)["'`]?(v?\d+\.\d+[\w.-]*)/ },
  { shape: "title with a number", files: /./, re: /\bVexa\b[\w ·—–-]{0,40}[(`]?\b(v\d+\.\d+[\w.-]*)/ },
  { shape: "title with a number", files: /./, re: /[\w-] \((v\d+\.\d+[\w.-]*)\)(?=["'`]| —)/ },
  { shape: "title with a number", files: /\.mdx?$/, re: /^#.* \((v\d+\.\d+[\w.-]*)\)$/ },
  { shape: "title with a number", files: /\.(py|[cm]?[jt]sx?|ya?ml)$/, re: /\btitle\s*[=:]\s*["'][^"']*\b(v?\d+\.\d+)/ },
];

function readText(root, file) {
  const path = join(root, file);
  try { if (!lstatSync(path).isFile()) return null; } catch { return null; }   // tracked, but deleted on disk
  const text = readFileSync(path, "utf8");
  return text.includes("\0") ? null : text;
}

// The line numbers of `text` that shared/checks/release/version.mjs writes.
function surfaceLines(file, text) {
  const lines = new Set();
  for (const s of SURFACES) {
    const m = s.file === file && s.re.exec(text);
    if (!m) continue;
    const first = text.slice(0, m.index).split("\n").length;
    m[0].split("\n").forEach((_, i) => lines.add(first + i));
  }
  return lines;
}

/** Every place that declares a version and is not one shared/checks/release/version.mjs writes. */
export function strayDeclarations(root = DEFAULT_ROOT) {
  const strays = [];
  let files = 0;
  for (const file of trackedFiles(root)) {
    if (NOT_READ.some((re) => re.test(file))) continue;
    const text = readText(root, file);
    if (text === null) continue;
    files++;
    const shapes = DECLARATIONS.filter((d) => d.files.test(file));
    const written = surfaceLines(file, text);
    text.split("\n").forEach((line, i) => {
      if (written.has(i + 1)) return;
      for (const d of shapes) {
        const m = d.re.exec(line);
        if (m) { strays.push({ file, line: i + 1, shape: d.shape, version: m[1] }); return; }
      }
    });
  }
  return { strays, files };
}

export function checkProductVersion(root = DEFAULT_ROOT) {
  const errs = checkVersions(root).map((b) => `${b.file} reads ${b.found}, VERSION reads ${b.want}: run \`node shared/checks/release/version.mjs set ${b.want}\``);
  const { strays, files } = strayDeclarations(root);
  const { allow } = JSON.parse(readFileSync(join(root, ALLOW_PATH), "utf8"));
  const used = new Set();
  for (const s of strays) {
    const key = Object.keys(allow).find((k) => (k.endsWith("/") ? s.file.startsWith(k) : s.file === k));
    if (key) { used.add(key); continue; }
    errs.push(`${s.file}:${s.line} writes the version ${s.version} (${s.shape}). Drop the number, or add the place to SURFACES in shared/checks/release/version.mjs so a release writes it; a version that is not the product's goes in ${ALLOW_PATH} with its reason`);
  }
  for (const key of Object.keys(allow)) {
    if (!allow[key]) errs.push(`${ALLOW_PATH}: ${key} gives no reason`);
    if (!used.has(key)) errs.push(`${ALLOW_PATH}: ${key} excuses nothing any more, remove it`);
  }
  if (!files) errs.push("no file was read: nothing was checked");
  return { errs, files, version: sourceVersion(root), surfaces: SURFACES.length, allowed: used.size };
}

if (process.argv[1] && process.argv[1] === fileURLToPath(import.meta.url)) {
  const at = process.argv.indexOf("--root");
  const res = checkProductVersion(at === -1 ? DEFAULT_ROOT : resolve(process.argv[at + 1]));
  for (const e of res.errs) console.error(`  ✗ ${e}`);
  if (res.errs.length) process.exit(1);
  console.log(`  ✓ product version ${res.version}: ${res.surfaces} surfaces agree, ${res.files} files write it nowhere else`);
}
