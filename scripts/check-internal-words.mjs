#!/usr/bin/env node
/**
 * check-internal-words.mjs — no tracked file names a machine, a host or a term that only makes sense
 * inside one contributor's own environment. A path under somebody's home directory or a host name on
 * a private network tells a reader nothing they can use, and breaks any script that depends on it.
 *
 *   node scripts/check-internal-words.mjs          scan every tracked file; exit 1 on a match
 *   node scripts/check-internal-words.mjs --all    also count what the allow file covers
 *
 * TWO SOURCES OF PATTERNS
 *   built in   Generic shapes only, below: a home directory with an account name in it, a checkout
 *              kept in a home "dev" folder, and host names under suffixes used on private networks.
 *   supplied   Optional extra regular expressions, one per line (blank lines and lines starting with
 *              "#" are skipped; matching ignores case). They are read from the first of these that is
 *              set or exists:
 *                INTERNAL_WORDS        the expressions themselves
 *                INTERNAL_WORDS_FILE   the path of a file that holds them
 *                <git dir>/info/internal-words
 *              The list is never part of the repository: a file git tracks is refused, and output
 *              names a supplied expression only by its line number, never its text or what it matched.
 *              With no list, only the built-in shapes are checked.
 *
 * ALLOWED PLACES — scripts/internal-words.allow.json maps a file, or a folder ending in "/", to the
 * reason it may match. An entry that no longer matches anything is harmless and can be removed.
 *
 * Exit codes: 0 clean, 1 matches found, 2 the check itself could not run.
 */
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, readFileSync } from "node:fs";
import { isAbsolute, join, relative, resolve } from "node:path";

const ROOT = process.cwd();
const ALLOW = "scripts/internal-words.allow.json";

// Accounts that exist in container images and CI runners, or stand for "your account here"; and
// `media`, a route of this product that also starts with /home/.
const NOT_A_PERSON = "(?:app|vexa|node|user|you|me|runner|ubuntu|debian|root|pwuser|media|[a-z0-9])";

const BUILT_IN = [
  { name: "home directory", re: new RegExp(`(?<![\\w./}])/(?:Users|home)/(?!${NOT_A_PERSON}[/"'\`\\s]|Shared/)[A-Za-z][\\w.-]*/`) },
  { name: "home directory", re: /\b[A-Z]:\\{1,2}Users\\{1,2}(?!Public|<)[\w.-]+\\/ },
  { name: "checkout in a home folder", re: /~\/dev\/\w/ },
  { name: "private network host", re: /(?<![\w.-])(?:[a-z0-9][a-z0-9-]*\.)+(?:ts\.net|lan|intranet|localdomain|home\.arpa)(?![\w-]|\.\w)/i },
];

function die(message) {
  console.error(`✗ internal-words — ${message}`);
  process.exit(2);
}

function git(...args) {
  return execFileSync("git", ["-c", "core.hooksPath=/dev/null", ...args], {
    cwd: ROOT, encoding: "utf8", maxBuffer: 1 << 28, stdio: ["ignore", "pipe", "pipe"],
  });
}

const tracked = git("ls-files", "-z").split("\0").filter(Boolean);

function suppliedText() {
  if (process.env.INTERNAL_WORDS) return process.env.INTERNAL_WORDS;
  const named = process.env.INTERNAL_WORDS_FILE;
  if (named && !existsSync(named)) die("INTERNAL_WORDS_FILE names a file that does not exist");
  const file = named ? resolve(ROOT, named) : resolve(ROOT, git("rev-parse", "--git-path", "info/internal-words").trim());
  if (!existsSync(file)) return "";
  const rel = relative(ROOT, file);
  if (!isAbsolute(rel) && tracked.includes(rel)) die("the supplied list is tracked by git; keep it outside the repository");
  return readFileSync(file, "utf8");
}

const supplied = [];
suppliedText().split(/\r?\n/).forEach((line, i) => {
  if (!line.trim() || line.startsWith("#")) return;
  // A SyntaxError quotes the expression, so report the line number instead of the error.
  try { supplied.push({ name: `supplied list, line ${i + 1}`, re: new RegExp(line, "iu") }); } catch { die(`line ${i + 1} of the supplied list is not a valid regular expression`); }
});
const patterns = [...BUILT_IN, ...supplied];

const allow = existsSync(join(ROOT, ALLOW)) ? JSON.parse(readFileSync(join(ROOT, ALLOW), "utf8")).allow : {};
for (const [path, reason] of Object.entries(allow)) {
  if (typeof reason !== "string" || !reason.trim()) die(`${ALLOW}: "${path}" has no reason`);
}
const isAllowed = (file) => Object.keys(allow).some((p) => (p.endsWith("/") ? file.startsWith(p) : file === p));

const found = [];
let covered = 0;
for (const file of tracked) {
  const abs = join(ROOT, file);
  let text;
  try {
    if (!lstatSync(abs).isFile()) continue;   // symlinks and submodules
    text = readFileSync(abs, "utf8");
  } catch { continue; }                       // deleted in the working tree
  if (text.includes("\0")) continue;          // binary
  if (!patterns.some((p) => p.re.test(text))) continue;
  const skip = isAllowed(file);
  text.split("\n").forEach((line, i) => {
    for (const p of patterns) {
      if (!p.re.test(line)) continue;
      if (skip) covered += 1;
      else found.push(`${file}:${i + 1}  ${p.name}`);
    }
  });
}

if (found.length) {
  console.error(`✗ internal-words — ${found.length} match(es):`);
  for (const f of found) console.error(`    ${f}`);
  console.error(`  Say what the code does, or use a neutral example value. A place that has to stay goes in ${ALLOW} with its reason.`);
  process.exit(1);
}
console.log(`  ✓ internal-words — ${tracked.length} tracked files, ${BUILT_IN.length} built-in and ${supplied.length} supplied patterns`
  + (process.argv.includes("--all") ? `, ${covered} match(es) in allowed places` : ""));
