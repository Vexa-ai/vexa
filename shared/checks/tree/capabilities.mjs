#!/usr/bin/env node
/**
 * The CAPABILITY REGISTER checker: what Vexa can do, one row per ability, held to the code.
 *
 * shared/docs/capabilities.json is the list. A row says what a person can do, on which platforms, whether
 * it is on, the setting that turns it on, and where its code, its test and its guide are. Two readers are
 * written from it, never by hand: the page shared/docs/docs/capabilities.mdx and the table in README.md.
 *
 *   node shared/checks/tree/capabilities.mjs           check, and list the rows with no test or no guide
 *   node shared/checks/tree/capabilities.mjs --write   write the page and the README table again
 *
 * WHAT FAILS: an empty, missing or unreadable register; an id used twice; a value outside its list; a
 * field missing or unknown; a test neither named nor "no test"; a code, test or guide path that does not exist; a setting whose name occurs
 * nowhere in the code; a page or README table that is not what the register writes.
 * A row names its test, or says "no test" in so many words: the page then shows it, and the output counts it.
 * WHAT DOES NOT FAIL: a row that says "no test", or one with no guide.
 * WHAT IT CANNOT SEE: that a row is true. It proves the code is there and the setting is named, not that
 * the ability works; the row's test does that.
 */
import { existsSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export const REGISTER_PATH = "shared/docs/capabilities.json";
export const PAGE_PATH = "shared/docs/docs/capabilities.mdx";
const README_PATH = "README.md";
const DOCS_ROOT = "shared/docs/docs/";
const START = "<!-- capabilities:start (written by shared/checks/tree/capabilities.mjs) -->";
const END = "<!-- capabilities:end -->";

/** Every area, in page order, with its heading. */
export const AREAS = {
  platforms: "Meeting platforms",
  bot: "The meeting bot",
  recording: "Recording",
  transcription: "Transcription",
  speakers: "Speakers",
  calendar: "Calendar",
  api: "API and integrations",
  access: "Users and access",
  dashboard: "Dashboard, extension and desktop",
  brain: "Brain",
  install: "Installing and running",
};
const PLATFORMS = ["Google Meet", "Microsoft Teams", "Zoom", "Jitsi", "Nextcloud Talk", "Discord",
  "LiveKit", "YouTube"];
const ON = ["always", "default", "opt-in"];
const STATUS = ["works", "experimental"];
const NO_TEST = "no test";
const FIELDS = ["id", "area", "name", "platforms", "on", "setting", "status", "code", "test", "docs"];
/** `"community": true` marks an ability written by a contributor; every other row leaves the field out. */
const OPTIONAL = ["community"];

/** The words of a setting that the code must name: `VEXA_FEATURES: calls` is two of them. */
const settingWords = (setting) => setting.split(": ");

/** Prose, tests, and what reads the register: a setting named only there is not a setting. */
const NOT_CODE = /\.(mdx?|png|svg|ico|woff2?|lock)$|(^|\/)tests?\/|\.test\.[^/]*$|(^|\/)test_[^/]*\.py$|_test\.py$|^shared\/(docs|checks)\//;

/** Which of `words` occur, as whole words, in the code. Files in `first` are read first; stops when all are found. */
function wordsInCode(root, words, first) {
  const left = new Map([...words].map((w) => [w, new RegExp(`(?<!\\w)${w.replace(/[.-]/g, "\\$&")}(?!\\w)`)]));
  const all = execFileSync("git", ["ls-files", "-co", "--exclude-standard", "-z"], { cwd: root, encoding: "utf8", maxBuffer: 64 << 20 }).split("\0");
  for (const f of new Set([...first, ...all])) {
    if (!left.size) break;
    if (!f || NOT_CODE.test(f) || !statSync(join(root, f), { throwIfNoEntry: false })?.isFile()) continue;
    const text = readFileSync(join(root, f), "utf8");
    for (const [w, pattern] of left) if (text.includes(w) && pattern.test(text)) left.delete(w);
  }
  return new Set([...words].filter((w) => !left.has(w)));
}

function rowErrors(root, row, at) {
  const errs = [];
  const oneOf = (field, list) => { if (!list.includes(row[field])) errs.push(`${at}: ${field} is ${JSON.stringify(row[field])}, not one of ${list.join(", ")}`); };
  for (const f of FIELDS) if (!(f in row)) errs.push(`${at}: ${f} is missing`);
  for (const f of Object.keys(row)) if (![...FIELDS, ...OPTIONAL].includes(f)) errs.push(`${at}: unknown field ${f}`);
  if (typeof row.id !== "string" || !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(row.id)) errs.push(`${at}: id must be lower-case words joined by "-"`);
  if (typeof row.name !== "string" || !row.name.trim() || /[|<>{}\n]/.test(row.name)) errs.push(`${at}: name must be one plain line`);
  oneOf("area", Object.keys(AREAS));
  oneOf("on", ON);
  oneOf("status", STATUS);
  if ("community" in row && row.community !== true) errs.push(`${at}: community is true, or left out`);
  if (row.community && row.on !== "opt-in") errs.push(`${at}: a community ability must be opt-in`);
  if (!Array.isArray(row.platforms)) errs.push(`${at}: platforms must be a list (empty when the ability is not tied to one)`);
  else for (const p of row.platforms) if (!PLATFORMS.includes(p)) errs.push(`${at}: platform ${JSON.stringify(p)} is not one of ${PLATFORMS.join(", ")}`);
  if (row.setting !== null && (typeof row.setting !== "string" || !settingWords(row.setting).every((w) => /^[\w.-]+$/.test(w)))) errs.push(`${at}: setting must be a name, "NAME: value", or null`);
  for (const f of ["code", "test", "docs"]) {
    const p = row[f];
    if ((f === "docs" && p === null) || (f === "test" && p === NO_TEST)) continue;
    if (typeof p !== "string" || !p || p.startsWith("/") || p.split("/").includes("..")) errs.push(`${at}: ${f} must be a path from the repository root${f === "test" ? `, or "${NO_TEST}"` : ""}`);
    else if (!existsSync(join(root, p))) errs.push(`${at}: ${f} path does not exist: ${p}`);
    else if (!statSync(join(root, p)).isFile()) errs.push(`${at}: ${f} must name a file, not a folder: ${p}`);
    else if (f === "docs" && !(p.startsWith(DOCS_ROOT) && p.endsWith(".mdx"))) errs.push(`${at}: docs must be a page under ${DOCS_ROOT}: ${p}`);
  }
  return errs;
}

function readRegister(root) {
  const file = join(root, REGISTER_PATH);
  if (!existsSync(file)) return { rows: [], errs: [`${REGISTER_PATH} is missing`] };
  let rows;
  try { rows = JSON.parse(readFileSync(file, "utf8")); }
  catch (e) { return { rows: [], errs: [`${REGISTER_PATH} is not JSON: ${e.message}`] }; }
  if (!Array.isArray(rows) || !rows.length) return { rows: [], errs: [`${REGISTER_PATH} lists no ability`] };

  const errs = [];
  const seen = new Set();
  rows.forEach((row, i) => {
    if (!row || typeof row !== "object" || Array.isArray(row)) { errs.push(`row ${i + 1} is not an object`); return; }
    const at = typeof row.id === "string" && row.id ? row.id : `row ${i + 1}`;
    if (seen.has(row.id)) errs.push(`${at}: id is used twice`);
    seen.add(row.id);
    errs.push(...rowErrors(root, row, at));
  });
  return { rows, errs };
}

function howOn({ on, setting }) {
  const name = setting && `\`${setting}\``;
  if (on === "always") return name ? `Always, ${name}` : "Always";
  if (on === "default") return name ? `On; change with ${name}` : "On";
  return name ? `Off; turn on with ${name}` : "When you set it up";
}

export function renderPage(rows) {
  const out = [
    "---",
    'title: "What Vexa can do"',
    'description: "Every ability of Vexa in one list: where it works, whether it is on, and its guide."',
    "---",
    "",
    `{/* Written by shared/checks/tree/capabilities.mjs from ${REGISTER_PATH}. Edit that file, then run: node shared/checks/tree/capabilities.mjs --write */}`,
    "",
    "Abilities marked *experimental* are in the code and can be tried, but are not yet proven in everyday use.",
    "Those marked *no test* have no automatic test of their own.",
    "Those marked *community-contributed* were written by a contributor and are off until you turn them on.",
    "",
  ];
  for (const [area, title] of Object.entries(AREAS)) {
    const mine = rows.filter((r) => r.area === area);
    if (!mine.length) continue;
    out.push(`## ${title}`, "", "| What | Where | On? | Guide |", "|---|---|---|---|");
    for (const r of mine) {
      const guide = r.docs ? `[Guide](/${r.docs.slice(DOCS_ROOT.length, -".mdx".length)})` : "";
      const marks = [r.community && "*community-contributed*", r.status === "experimental" && "*experimental*", r.test === NO_TEST && "*no test*"].filter(Boolean);
      out.push(`| ${r.name}${marks.length ? ` (${marks.join(", ")})` : ""} | ${r.platforms.join(", ")} | ${howOn(r)} | ${guide} |`);
    }
    out.push("");
  }
  return out.join("\n");
}

export function renderReadmeTable(rows) {
  const out = ["| Area | Works | Experimental |", "|---|---|---|"];
  for (const [area, title] of Object.entries(AREAS)) {
    const count = (status) => rows.filter((r) => r.area === area && r.status === status).length;
    if (count("works") + count("experimental")) out.push(`| ${title} | ${count("works")} | ${count("experimental")} |`);
  }
  return out.join("\n");
}

/** README.md with the table between its markers replaced; null when the markers are not there. */
function withTable(readme, rows) {
  const from = readme.indexOf(START), to = readme.indexOf(END);
  if (from < 0 || to < from) return null;
  return `${readme.slice(0, from + START.length)}\n\n${renderReadmeTable(rows)}\n\n${readme.slice(to)}`;
}

const read = (root, p) => (existsSync(join(root, p)) ? readFileSync(join(root, p), "utf8") : "");

export function checkCapabilities(root) {
  const { rows, errs } = readRegister(root);
  const result = { errs, rows: rows.length, noTest: [], noDocs: [] };
  if (errs.length) return result;

  const found = wordsInCode(root, new Set(rows.flatMap((r) => (r.setting ? settingWords(r.setting) : []))), rows.map((r) => r.code));
  for (const r of rows)
    for (const w of r.setting ? settingWords(r.setting) : [])
      if (!found.has(w)) errs.push(`${r.id}: setting ${w} occurs nowhere in the code`);

  const again = "run: node shared/checks/tree/capabilities.mjs --write";
  if (read(root, PAGE_PATH) !== renderPage(rows)) errs.push(`${PAGE_PATH} is not what the register writes; ${again}`);
  const readme = read(root, README_PATH);
  const fresh = withTable(readme, rows);
  if (fresh === null) errs.push(`${README_PATH} has lost the capabilities:start / capabilities:end markers`);
  else if (fresh !== readme) errs.push(`the capability table in ${README_PATH} is not what the register writes; ${again}`);

  result.noTest = rows.filter((r) => r.test === NO_TEST).map((r) => r.id);
  result.noDocs = rows.filter((r) => !r.docs).map((r) => r.id);
  return result;
}

/** Write the page and the README table; returns the errors that stopped it. */
export function writePages(root) {
  const { rows, errs } = readRegister(root);
  if (errs.length) return errs;
  const readme = withTable(read(root, README_PATH), rows);
  if (readme === null) return [`${README_PATH} has lost the capabilities:start / capabilities:end markers`];
  writeFileSync(join(root, PAGE_PATH), renderPage(rows));
  writeFileSync(join(root, README_PATH), readme);
  return [];
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const root = process.cwd();
  const errs = process.argv.includes("--write") ? writePages(root) : [];
  const res = errs.length ? { errs } : checkCapabilities(root);
  for (const e of res.errs) console.error(`  ✗ ${e}`);
  if (res.errs.length) process.exit(1);
  console.log(`${res.rows} abilities\nno test (${res.noTest.length}): ${res.noTest.join(", ")}\nno guide (${res.noDocs.length}): ${res.noDocs.join(", ")}`);
}
