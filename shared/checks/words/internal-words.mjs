#!/usr/bin/env node
/**
 * internal-words.mjs — no tracked file names a machine, a host or a term that only makes sense
 * inside one contributor's own environment. A path under somebody's home directory or a host name on
 * a private network tells a reader nothing they can use, and breaks any script that depends on it.
 *
 *   node shared/checks/words/internal-words.mjs               scan every tracked file; exit 1 on a match
 *   node shared/checks/words/internal-words.mjs --all         also count what the allow file covers
 *   node shared/checks/words/internal-words.mjs --root <dir>  scan the repository that holds <dir>
 *
 * The repository scanned is the one this script is in, wherever it is run from, unless --root names
 * another. A run that reads no file at all stops with exit 2: it has checked nothing.
 *
 * TWO SOURCES OF PATTERNS
 *   built in   Generic shapes only, below: a home directory with an account name in it, a checkout
 *              kept in a home "dev" folder, host names under suffixes used on private networks, a
 *              meeting code that does not look invented, a Zoom or Teams meeting number or
 *              passcode that does not look invented, a long record number quoted in prose, a
 *              numbered deployment revision, and a decision cited by who made it or by a planning
 *              document's section instead of stated.
 *   supplied   Optional extra regular expressions, one per line (blank lines and lines starting with
 *              "#" are skipped; matching ignores case). They are read from the first of these that is
 *              set or exists:
 *                INTERNAL_WORDS        the expressions themselves
 *                INTERNAL_WORDS_FILE   the path of a file that holds them
 *                <git dir>/info/internal-words
 *              The list is never part of the repository: a file git tracks is refused, and output
 *              names a supplied expression only by its line number, never its text or what it matched.
 *              With no list, only the built-in shapes are checked, and the result says so.
 *
 * ALLOWED PLACES — shared/checks/settings/internal-words.allow.json maps a file, or a folder ending in "/", to the
 * reason it may match. An entry that no longer matches anything is harmless and can be removed.
 *
 * Exit codes: 0 clean, 1 matches found, 2 the check itself could not run.
 */
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, readFileSync } from "node:fs";
import { dirname, isAbsolute, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ALLOW = "shared/checks/settings/internal-words.allow.json";

// Accounts that exist in container images and CI runners, or stand for "your account here"; and
// `media`, a route of this product that also starts with /home/.
const NOT_A_PERSON = "(?:app|vexa|node|user|you|me|runner|ubuntu|debian|root|pwuser|media|[a-z0-9])";

// A meeting code reads as invented when a group is one repeated letter or a run of the alphabet
// (aaa-bbbb-ccc, abc-defg-hij, xyz-wxyz-abc), or when the groups read as words (three vowels or more).
const run = (s) => [...s].every((c, i) => i === 0 || (c.charCodeAt(0) - s.charCodeAt(i - 1) + 26) % 26 === 1);
const same = (s) => [...s].every((c) => c === s[0]);
const inventedCode = (code) => {
  const groups = code.split("-");
  return groups.some((g) => same(g) || run(g)) || (code.match(/[aeiou]/g) || []).length >= 3;
};

// A meeting number reads as invented when it holds four zeros in a row, one digit six times in a
// row, or six digits that count up or down (1234567890, 85000000071, 98765432101).
const counts = (d) => [...d].some((_, i) => i + 6 <= d.length && [1, 9].some((step) =>
  [...d.slice(i, i + 6)].every((c, j, s) => j === 0 || (Number(c) - Number(s[j - 1]) + 10) % 10 === step)));
const inventedNumber = (match) => {
  const digits = /\d+$/.exec(match)[0];
  return /0{4}|(\d)\1{5}/.test(digits) || counts(digits);
};

// A passcode reads as invented when it is short, is filled in from a variable or elided, or says
// what it is (TESTPASSCODE, placeholder-pwd, sEcReT123).
const inventedPasscode = (match) => {
  const value = match.slice(match.lastIndexOf("=") + 1).replace(/%[0-9a-f]{2}/gi, "");
  return value.length < 8 || /[${}<>*…]|\.\.\./.test(value)
    || /test|fake|example|placeholder|sample|dummy|fixture|redact|pass|secret|pwd|abc|xyz|xxx/i.test(value);
};

// `ok(text)` is an optional second test on what an expression matched: true means it is not a find.
const BUILT_IN = [
  { name: "home directory", re: new RegExp(`(?<![\\w./}])/(?:Users|home)/(?!${NOT_A_PERSON}[/"'\`\\s]|Shared/)[A-Za-z][\\w.-]*/`) },
  { name: "home directory", re: /\b[A-Z]:\\{1,2}Users\\{1,2}(?!Public|<)[\w.-]+\\/ },
  { name: "checkout in a home folder", re: /~\/dev\/\w/ },
  { name: "private network host", re: /(?<![\w.-])(?:[a-z0-9][a-z0-9-]*\.)+(?:ts\.net|lan|intranet|localdomain|home\.arpa)(?![\w-]|\.\w)/i },
  { name: "meeting code", re: /(?<![\w-])[a-z]{3}-[a-z]{4}-[a-z]{3}(?![\w-])/g, ok: inventedCode },
  { name: "meeting number", re: /(?:zoom[\w.-]*\.(?:us|com)\/(?:j|w|s|wc)\/|teams\.[\w.-]+\/meet\/|\/meetup-join\/|native_meeting_id\\?["']?\s*[:=]\s*\\?["'])\d{9,17}(?!\d)/gi, ok: inventedNumber },
  { name: "meeting passcode", re: /(?:zoom[\w.-]*\.(?:us|com)\/(?:j|w|s|wc)\/\d+(?:\/join)?|teams\.[\w.-]+\/[^\s"'`]*?meet\/\d+)\?(?:[^\s"'`#]*?&)?(?:pwd|p)=[^&\s"'`#)\\]+/gi, ok: inventedPasscode },
  { name: "record number in prose", re: /\b(?:rows?|meetings?|users?) (?!9000\d\b)\d{5,}\b/ },
  { name: "deployment revision", re: /\bstage rev \d+/i },
  { name: "decision cited, not stated", re: /\b(?:founder|owner) ruling|\bfounder(?:'s)? (?:ruled|decision|direction)s?\b|\bfounder,? \d{4}-\d\d|\bPRD (?:decision |§|\d)/i },
];

// True when `p` finds something in `text` that its `ok` test does not excuse.
function hits(p, text) {
  if (!p.ok) return p.re.test(text);
  return (text.match(p.re) || []).some((m) => !p.ok(m));
}

function die(message) {
  console.error(`✗ internal-words — ${message}`);
  process.exit(2);
}

function gitIn(cwd, ...args) {
  return execFileSync("git", ["-c", "core.hooksPath=/dev/null", ...args], {
    cwd, encoding: "utf8", maxBuffer: 1 << 28, stdio: ["ignore", "pipe", "pipe"],
  });
}

// The repository root: of --root when given, else of the folder this script is in.
const rootArg = process.argv.indexOf("--root");
if (rootArg !== -1 && !process.argv[rootArg + 1]) die("--root needs a folder");
const START = rootArg !== -1 ? resolve(process.argv[rootArg + 1]) : dirname(fileURLToPath(import.meta.url));
let ROOT;
try { ROOT = gitIn(START, "rev-parse", "--show-toplevel").trim(); } catch { die(`no git repository at ${START}`); }
const git = (...args) => gitIn(ROOT, ...args);

const tracked = git("ls-files", "-z").split("\0").filter(Boolean);

function suppliedText() {
  if (process.env.INTERNAL_WORDS) return process.env.INTERNAL_WORDS;
  const named = process.env.INTERNAL_WORDS_FILE;
  const file = named ? resolve(ROOT, named) : resolve(ROOT, git("rev-parse", "--git-path", "info/internal-words").trim());
  if (named && !existsSync(file)) die("INTERNAL_WORDS_FILE names a file that does not exist");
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
let scanned = 0;
for (const file of tracked) {
  const abs = join(ROOT, file);
  let text;
  try {
    if (!lstatSync(abs).isFile()) continue;   // symlinks and submodules
    text = readFileSync(abs, "utf8");
  } catch { continue; }                       // deleted in the working tree
  if (text.includes("\0")) continue;          // binary
  scanned += 1;
  if (!patterns.some((p) => hits(p, text))) continue;
  const skip = isAllowed(file);
  text.split("\n").forEach((line, i) => {
    for (const p of patterns) {
      if (!hits(p, line)) continue;
      if (skip) covered += 1;
      else found.push(`${file}:${i + 1}  ${p.name}`);
    }
  });
}

if (!scanned) die(`no file was read under ${ROOT}: nothing was checked`);

if (found.length) {
  console.error(`✗ internal-words — ${found.length} match(es):`);
  for (const f of found) console.error(`    ${f}`);
  console.error(`  Say what the code does, or use a neutral example value. A place that has to stay goes in ${ALLOW} with its reason.`);
  process.exit(1);
}
console.log(`  ✓ internal-words — ${scanned} files read, ${BUILT_IN.length} built-in patterns, `
  + (supplied.length ? `${supplied.length} supplied` : "no supplied list: only the built-in shapes were checked")
  + (process.argv.includes("--all") ? `, ${covered} match(es) in allowed places` : ""));
