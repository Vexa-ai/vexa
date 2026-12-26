#!/usr/bin/env node
/**
 * The FACT-PARITY checker — P23, one writer per fact, applied to facts that are not data carriers
 * but LITERALS: a set of statuses, a mark, a sentence, a regex, a default URL.
 *
 * THE ARGUMENT IS ONE CONTROL CASE. `config_preflight.py` is vendored byte-identically into six
 * packages and has never drifted, because `gate:config-contract` fails the build on byte-inequality.
 * It is the only cross-image constant in this repository with a parity gate, and it is the only
 * multiply-written fact that has held. Every other one on the 2026-09-03 SSOT survey has either
 * drifted or is one edit from drifting — including four that carry a comment asserting the copies
 * are "kept identical on purpose".
 *
 * WHAT THIS IS NOT. It is not a refactor. Where one canonical definition can be imported by the
 * others without anybody deciding anything, this PR imports it and the fact is ENFORCED. Where
 * agreeing requires choosing which of two live answers is right — which slug the server writes,
 * whether a `joining` meeting is live — the gate does NOT pick. It records both answers, names the
 * decision, and refuses to let either side move without saying so. A gate that guesses a product
 * decision is worse than no gate: it makes the wrong answer permanent and calls it enforcement.
 *
 * THE MANIFEST (`shared/checks/parity.json`) is the deliverable. Each fact declares:
 *   kind          file-bytes | literal | set | regex-source | header | prose | flag
 *   sites[]       {path, pattern} — `pattern` is a JS regex with exactly ONE capture group; it must
 *                 match exactly once in the file. Zero matches or two is a STALE MANIFEST and fails:
 *                 the manifest cannot quietly stop describing the tree.
 *   extends       (set facts) the id of a base set fact this one must contain, member for member.
 *   enforced      true  → every site must agree. This is the teeth.
 *                 false → the fact has ALREADY DRIFTED and agreeing needs a decision. The distinct
 *                         values are pinned in `distinct` and `decision` names what must be settled.
 *                         The gate then fails if what it finds differs from what is pinned — so a
 *                         drifted fact cannot move without a human writing down that it moved — and
 *                         fails if the sites have come into agreement, which means the decision was
 *                         taken and `enforced` should now be true. The ledger can only shrink.
 *
 * `regex-source` is a seam, stated as one: for a Python↔TypeScript pair there is no shared module to
 * import (ADR-0036 item 10), so what is compared is the regex SOURCE STRING. Two engines can still
 * read one source differently; string equality is the strongest check available without a mechanism
 * that does not exist, and it is strictly better than the nothing that is there today.
 */
import { readFileSync, writeFileSync, existsSync, readdirSync, realpathSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { candidates, importsShared } from "./service-layouts.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const DEFAULT_ROOT = join(HERE, "..", "..", "..");
export const MANIFEST_PATH = "shared/checks/parity.json";

export function loadManifest(root = DEFAULT_ROOT) {
  const p = join(root, MANIFEST_PATH);
  if (!existsSync(p)) return { facts: [] };
  return JSON.parse(readFileSync(p, "utf8"));
}

/**
 * The PROSE normaliser. A sentence that must read the same to a stranger is carried differently in
 * every file that holds it: a Python implicit-concat splits it at whichever word hit the margin, a
 * markdown blockquote prefixes every line with "> " and hard-wraps, a TS template literal keeps it
 * on one line. Those are carrier artefacts, not different sentences, and a byte comparator would
 * report five spellings where a reader sees one. So prose is compared after the carrier is removed:
 * quote markers, concatenation seams and every whitespace run collapse to single spaces.
 * What is NOT normalised: apostrophes. U+2019 vs U+0027 is a real difference in text a stranger
 * reads, and the rig's copy differs from every other in exactly that way.
 */
export const asProse = (raw) => raw
  .replace(/\\n/g, " ")                  // an escaped newline inside a source string literal
  .replace(/^[ \t]*>[ \t]?/gm, " ")      // markdown blockquote marker
  .replace(/["`]/g, "")                   // string delimiters — but NEVER the apostrophe
  .replace(/"\s*\n\s*"/g, "")           // Python/TS implicit string concatenation seam
  .replace(/\s+/g, " ")
  .trim();

/** The set-comparison normaliser: a delimited list of quoted members → a sorted, de-duped array. */
export const asSet = (raw) => [...new Set(
  raw.split(/[,|\s]+/).map((t) => t.replace(/^[\s'"`\[({]+|[\s'"`\])}]+$/g, "")).filter(Boolean),
)].sort();

/** The HEADER normaliser. An HTTP field name is case-insensitive (RFC 9110 section 5.1), so
 *  `x-vexa-identity` and `X-Vexa-Identity` name one header and must not read as two answers; any
 *  other difference (a hyphen, a letter) still does. */
export const asHeader = (raw) => raw.trim().toLowerCase();

/** The FLAG normaliser. A switch is written `False` in a Python table and `off` in a policy file's
 *  front matter; those are one answer. Anything that is neither on nor off is returned marked, so
 *  the site disagrees with every real answer and the failure names it — never coerced to a side. */
const FLAG_ON = new Set(["true", "on", "yes", "1"]);
const FLAG_OFF = new Set(["false", "off", "no", "0"]);
export const asFlag = (raw) => {
  const v = String(raw).trim().replace(/^["']|["']$/g, "").toLowerCase();
  return FLAG_ON.has(v) ? "on" : FLAG_OFF.has(v) ? "off" : `${raw.trim()} (not a switch)`;
};

/** Read one site's value. Returns {value} or {error}. */
export function readSite(fact, site, root) {
  const found = candidates(site.path, root);
  // `library`: a service that imports the shared module has no copy of its own to compare.
  if (!found.length && fact.library && importsShared(site.path, fact.library, root)) return { shared: true };
  if (found.length > 1) {
    const read = found.map((path) => readSite(fact, { ...site, path }, root)).filter((r) => !r.error);
    return read.length === 1 ? read[0]
      : { error: `${site.path} moved, and ${read.length || "none"} of ${found.join(", ")} carries the fact: name the one that does in ${MANIFEST_PATH}` };
  }
  const abs = join(root, found[0] || site.path);
  if (!existsSync(abs)) return { error: `${site.path} does not exist (the manifest names a file the tree does not have)` };
  const text = readFileSync(abs, "utf8");
  if (fact.kind === "file-bytes") return { value: text, line: 1, path: found[0] };

  let re;
  try { re = new RegExp(site.pattern, site.flags || "m"); }
  catch (e) { return { error: `${site.path}: the manifest's own pattern does not compile — ${e.message}` }; }
  const all = [...text.matchAll(new RegExp(re.source, (re.flags.includes("g") ? re.flags : re.flags + "g")))];
  if (all.length === 0)
    return { error: `${site.path}: the manifest's pattern matches nothing — either the fact moved or the site is gone. Re-anchor it or delete the site; a pattern that matches nothing silently stops checking.` };
  if (all.length > 1 && !site.all)
    return { error: `${site.path}: the manifest's pattern matches ${all.length} times — anchor it to exactly one, or set "all": true if EVERY occurrence in this file must carry the same value.` };
  if (site.all) {
    // "all": the fact is written several times in ONE file (five contracts carry the placeholder
    // list once per key). Every occurrence must agree with every other before the file contributes
    // a value at all, so an intra-file disagreement is named where it happens rather than being
    // averaged into whichever match came first.
    const vals = all.map((x) => x[1]);
    const norm = (v) => fact.kind === "set" ? asSet(v).join(" · ") : fact.kind === "prose" ? asProse(v)
      : fact.kind === "header" ? asHeader(v) : fact.kind === "flag" ? asFlag(v) : v;
    const distinctHere = [...new Set(vals.map(norm))];
    if (distinctHere.length > 1)
      return { error: `${site.path}: this file writes the fact ${all.length} times and its own copies disagree — ${distinctHere.map((v) => JSON.stringify(v.slice(0, 80))).join(" vs ")}` };
  }
  const m = all[0];
  if (m[1] === undefined) return { error: `${site.path}: the manifest's pattern has no capture group` };
  const line = text.slice(0, m.index).split("\n").length;
  const raw = m[1];
  const value = fact.kind === "set" ? asSet(raw).join(" · ")
    : fact.kind === "prose" ? asProse(raw)
    : fact.kind === "header" ? asHeader(raw)
    : fact.kind === "flag" ? asFlag(raw)
    : raw;
  return { value, line, raw, path: found[0] };
}

/** Check one fact. Returns {id, errs[], readErrs[], values: Map(value -> [site…]), distinct[]} */
export function checkFact(fact, root = DEFAULT_ROOT) {
  const errs = [];
  const readErrs = [];
  const byValue = new Map();
  for (const site of fact.sites || []) {
    const r = readSite(fact, site, root);
    if (r.shared) continue;
    if (r.error) { errs.push(`${fact.id}: ${r.error}`); readErrs.push(r.error); continue; }
    if (!byValue.has(r.value)) byValue.set(r.value, []);
    byValue.get(r.value).push(`${site.path}:${r.line}`);
  }
  const distinct = [...byValue.keys()].sort();
  // value -> the FILES that give it (paths only: a line number moves with any edit above it, and a
  // ledger that reds on whitespace is a ledger people stop reading)
  const answers = distinct.map((v) => ({ value: v, sites: byValue.get(v).map((x) => x.split(":")[0]).sort() }));

  if (fact.enforced) {
    if (distinct.length > 1) {
      const groups = distinct.map((v, i) => `        (${i + 1}) ${short(v)}\n            ${byValue.get(v).join("\n            ")}`).join("\n");
      errs.push(`${fact.id} — "${fact.fact}" is written ${(fact.sites || []).length} times and they DISAGREE (${distinct.length} answers):\n${groups}\n        canonical: ${fact.canonical || "(none declared)"} — ${fact.how_to_agree || "make every site read the canonical definition"}`);
    }
  } else {
    // WHAT IS PINNED IS THE MAPPING, not the set of answers. Pinning only the distinct VALUES let a
    // site change sides in silence: flip core/agent's runtime hostname from runtime-api to runtime
    // and both values are still present, so a set comparison sees no change while the tree just
    // moved. A ledger entry has to say WHO gives WHICH answer, or it is not a baseline.
    const pinned = JSON.stringify(fact.answers || []);
    if (distinct.length === 1 && (fact.sites || []).length > 1)
      errs.push(`${fact.id} — "${fact.fact}" is now IN PARITY across all ${(fact.sites || []).length} sites. The decision it was waiting on ("${fact.decision}") has been taken: set "enforced": true in ${MANIFEST_PATH} so it can never drift again. The ledger only shrinks.`);
    else if (JSON.stringify(answers) !== pinned) {
      const render = (a) => a.map((x) => `          ${short(x.value)}\n            ${x.sites.join("\n            ")}`).join("\n");
      errs.push(`${fact.id} — "${fact.fact}" has CHANGED since it was recorded, and it is a fact nobody has decided yet.\n        recorded:\n${render(fact.answers || []) || "          (nothing)"}\n        found:\n${render(answers)}\n        Either make the sites agree and set "enforced": true, or re-record with \`node shared/checks/tree/parity.mjs --record\` so the ledger still tells the truth — the diff it writes IS the review. Decision pending: ${fact.decision}`);
    }
  }
  return { id: fact.id, errs, readErrs, byValue, distinct, answers };
}

const short = (v) => {
  const one = String(v).replace(/\s+/g, " ").trim();
  return one.length > 160 ? one.slice(0, 157) + "…" : one;
};

// A declared site list is only a real inventory if nothing ELSE writes the fact. `forbid_elsewhere`
// names the literal and the trees to sweep: any non-test source file outside the declared sites that
// contains it fails the gate. Without this, single-sourcing a mark today just means someone retypes
// it next month and the manifest keeps reporting green over two writers.
const SWEEP_SKIP = new Set(["node_modules", "dist", ".turbo", "__pycache__", ".venv", ".next",
                            "coverage", "test-results", "playwright-report", "tests", "__tests__"]);
const SWEEP_EXT = /\.(py|ts|tsx|js|jsx|mjs|cjs|sh|sql|json|yml|yaml|md)$/;
// An image recipe has no extension to match on (`Dockerfile`, `Dockerfile.lite`), and a version pin
// is exactly the fact one is most likely to retype.
const SWEEP_DOCKERFILE = /^Dockerfile(\.[A-Za-z0-9_-]+)?$/;
const sweepTestFile = (n) => /^test_.*\.py$/.test(n) || /_test\.py$/.test(n) || /\.(test|spec)\.[cm]?[jt]sx?$/.test(n);

// Every file the sweep reads under `dir`, with its text. One check sweeps the same trees once per
// fact, so it passes a `trees` map and each tree is read once.
function readTree(dir, trees) {
  if (trees.has(dir)) return trees.get(dir);
  const files = [];
  (function walk(d) {
    let names; try { names = readdirSync(d); } catch { return; }
    for (const name of names) {
      if (name.startsWith(".") || SWEEP_SKIP.has(name)) continue;
      const p = join(d, name);
      let st; try { st = statSync(p); } catch { continue; }
      if (st.isDirectory()) { walk(p); continue; }
      if (!(SWEEP_EXT.test(name) || SWEEP_DOCKERFILE.test(name)) || sweepTestFile(name)) continue;
      try { files.push([p, readFileSync(p, "utf8")]); } catch { /* unreadable: nothing to sweep */ }
    }
  })(dir);
  trees.set(dir, files);
  return files;
}

/** Every non-test source file outside `fact.sites` that still writes the literal. */
export function strayWriters(fact, root = DEFAULT_ROOT, trees = new Map()) {
  if (!fact.forbid_elsewhere) return [];
  const declared = new Set((fact.sites || []).flatMap((s) => candidates(s.path, root)));
  const hits = [];
  for (const r of fact.scan || ["core", "meetings", "brain", "clients", "deploy", "services", "libs", "sdks", "meetings/gateway/tests/conformance"])
    if (existsSync(join(root, r))) for (const [p, text] of readTree(join(root, r), trees)) {
      const i = text.indexOf(fact.forbid_elsewhere);
      if (i >= 0) hits.push({ path: p.slice(root.length + 1).replace(/\\/g, "/"), line: text.slice(0, i).split("\n").length });
    }
  return hits.filter((h) => !declared.has(h.path));
}

export function checkParity(root = DEFAULT_ROOT) {
  const manifest = loadManifest(root);
  const errs = [];
  const results = [];
  const seen = new Set();
  const trees = new Map();
  for (const fact of manifest.facts || []) {
    if (seen.has(fact.id)) { errs.push(`duplicate fact id "${fact.id}"`); continue; }
    seen.add(fact.id);
    if (!fact.enforced && !fact.decision)
      errs.push(`${fact.id}: an unenforced fact must name the decision that would settle it ("decision")`);
    const r = checkFact(fact, root);
    for (const h of strayWriters(fact, root, trees))
      r.errs.push(`${fact.id}: ${h.path}:${h.line} writes "${fact.forbid_elsewhere}" and is not a declared site — read it from ${fact.canonical || "the canonical definition"} instead, or add the site to ${MANIFEST_PATH} and say why a third writer is right.`);
    results.push(r);
    errs.push(...r.errs);
  }
  // `extends`: a SET fact that is a base list plus extras (a credential that also refuses its own
  // published values) must contain every member of the base fact, so the base list can grow in one
  // place and every extended copy is made to follow. Checked only when both facts are themselves in
  // agreement; a disagreement is already its own error.
  const byId = new Map(results.map((r) => [r.id, r]));
  for (const fact of manifest.facts || []) {
    if (!fact.extends) continue;
    const base = (manifest.facts || []).find((f) => f.id === fact.extends);
    if (!base || base.kind !== "set" || fact.kind !== "set") {
      errs.push(`${fact.id}: "extends" names "${fact.extends}", which is not a set fact in ${MANIFEST_PATH}`);
      continue;
    }
    const mine = byId.get(fact.id), theirs = byId.get(base.id);
    if (!mine || !theirs || mine.distinct.length !== 1 || theirs.distinct.length !== 1) continue;
    const have = new Set(mine.distinct[0].split(" · "));
    const missing = theirs.distinct[0].split(" · ").filter((v) => !have.has(v));
    if (missing.length)
      errs.push(`${fact.id} extends ${base.id} but lacks ${missing.join(", ")}: every value the base list refuses, this list must refuse too`);
  }
  const enforced = (manifest.facts || []).filter((f) => f.enforced);
  const ledger = (manifest.facts || []).filter((f) => !f.enforced);
  const siteCount = (manifest.facts || []).reduce((n, f) => n + (f.sites || []).length, 0);
  return { manifest, results, errs, enforced, ledger, siteCount };
}

/**
 * Write today's answers into each LEDGER fact's `distinct`. This is how a drifted fact is BASELINED,
 * never how one is fixed: it records what the tree says so that the next change to any copy has to
 * be written down. Run it deliberately — the diff it produces IS the review — and never to make a
 * red gate quiet, which is the one use that would turn the ledger back into wallpaper.
 */
export function recordLedger(root = DEFAULT_ROOT) {
  const { manifest, results } = checkParity(root);
  let changed = 0;
  const skipped = [];
  for (const fact of manifest.facts || []) {
    if (fact.enforced) continue;
    const r = results.find((x) => x.id === fact.id);
    if (!r) continue;
    // A site that cannot be read gives no answer, so recording now would pin a shorter answer set.
    if (r.readErrs.length) { skipped.push(`${fact.id} — ${r.readErrs.join("; ")}`); continue; }
    const next = r.answers;
    if (JSON.stringify(next) !== JSON.stringify(fact.answers || [])) { fact.answers = next; delete fact.distinct; changed++; }
  }
  writeFileSync(join(root, MANIFEST_PATH), JSON.stringify(manifest, null, 2) + "\n");
  return { changed, skipped };
}

// CLI: `node shared/checks/tree/parity.mjs [--ledger|--record]`, compared by real path so a run under a
// symlinked directory (macOS's /var) is still a run.
if (process.argv[1] && realpathSync(fileURLToPath(import.meta.url)) === realpathSync(process.argv[1])) {
  if (process.argv.includes("--record")) {
    const { changed, skipped } = recordLedger();
    console.log(`recorded today's answers for ${changed} ledger fact(s) in ${MANIFEST_PATH} — read the diff, it is the review`);
    for (const s of skipped) console.log(`✗ not recorded, a site could not be read: ${s}`);
    process.exit(skipped.length ? 1 : 0);
  }
  const res = checkParity();
  if (process.argv.includes("--ledger")) {
    for (const f of res.ledger) {
      const r = res.results.find((x) => x.id === f.id);
      console.log(`\n■ ${f.id} — ${f.fact}   (${(f.sites || []).length} sites, ${r.distinct.length} answers)`);
      console.log(`  decision: ${f.decision}`);
      for (const v of r.distinct) {
        console.log(`   • ${short(v)}`);
        for (const s of r.byValue.get(v)) console.log(`       ${s}`);
      }
    }
  } else {
    for (const e of res.errs) console.log("✗ " + e);
    console.log(`${res.enforced.length} enforced fact(s) · ${res.ledger.length} on the drift ledger · ${res.siteCount} sites · ${res.errs.length} error(s)`);
  }
  process.exit(res.errs.length ? 1 : 0);
}
