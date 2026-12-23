#!/usr/bin/env node
// Look for credentials in the text a change adds, or in the whole tree.
//
//   node shared/checks/secret-scan.mjs --since <rev>   lines added between <rev> and HEAD
//   node shared/checks/secret-scan.mjs --tree          every tracked text file
//
// Each rule is a provider's own token shape, long and distinctive enough that ordinary text does not
// match it. A finding names the rule and the place and never prints the value. A string that only
// looks like a credential goes into secret-scan.allow.json with the reason, by file and fingerprint.
// Exit 0 clean, 1 on a finding or an allow entry that matches nothing, 2 when the text cannot be read.

import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ALLOW_FILE = "shared/checks/secret-scan.allow.json";

export const RULES = [
  ["private key", /-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----\s*(?:\\n)?[A-Za-z0-9+/=\s]{40,}/],
  ["age private key", /\bAGE-SECRET-KEY-1[0-9A-Z]{58}\b/],
  ["AWS access key id", /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/],
  ["GitHub token", /\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b/],
  ["GitLab token", /\bglpat-[A-Za-z0-9_-]{20,}/],
  ["Google API key", /\bAIza[0-9A-Za-z_-]{35}\b/],
  ["Google OAuth client secret", /\bGOCSPX-[0-9A-Za-z_-]{28}\b/],
  ["Google refresh token", /\b1\/\/0[0-9A-Za-z_-]{60,}/],
  ["Slack token", /\bxox[abeoprs]-[0-9A-Za-z-]{20,}/],
  ["Slack webhook", /hooks\.slack\.com\/services\/T[0-9A-Z]{8,}\/B[0-9A-Z]{8,}\/[0-9A-Za-z]{20,}/],
  ["Stripe live key", /\b[sr]k_live_[0-9A-Za-z]{20,}/],
  ["Stripe webhook secret", /\bwhsec_[0-9A-Za-z+/]{32,}/],
  ["Anthropic key", /\bsk-ant-[a-z0-9]+-[0-9A-Za-z_-]{40,}/],
  ["OpenAI key", /\bsk-(?:proj-|svcacct-)?[0-9A-Za-z_-]{20,}T3BlbkFJ[0-9A-Za-z_-]{20,}/],
  ["OpenRouter key", /\bsk-or-v1-[0-9a-f]{64}\b/],
  ["Groq key", /\bgsk_[0-9A-Za-z]{48,}\b/],
  ["Hugging Face token", /\bhf_[A-Za-z]{34}\b/],
  ["npm token", /\bnpm_[0-9A-Za-z]{36}\b/],
  ["PyPI token", /\bpypi-AgEIcHlwaS5vcmc[0-9A-Za-z_-]{50,}/],
  ["Docker Hub token", /\bdckr_(?:pat|oat)_[0-9A-Za-z_-]{27,}/],
  ["SendGrid key", /\bSG\.[0-9A-Za-z_-]{22}\.[0-9A-Za-z_-]{43}\b/],
  ["Telegram bot token", /\b[0-9]{8,10}:AA[0-9A-Za-z_-]{33}\b/],
  ["DigitalOcean token", /\bdo[opr]_v1_[0-9a-f]{64}\b/],
  ["Azure storage key", /AccountKey=[A-Za-z0-9+/]{86}==/],
];

export const fingerprint = (value) => createHash("sha256").update(value).digest("hex").slice(0, 16);

/** files: [{ file, text, lineOf(index) }] → [{ file, line, rule, fingerprint }] */
export function scan(files) {
  const found = [];
  for (const { file, text, lineOf } of files) {
    for (const [rule, re] of RULES) {
      for (const m of text.matchAll(new RegExp(re.source, "g"))) {
        found.push({ file, line: lineOf(m.index), rule, fingerprint: fingerprint(m[0].trim()) });
      }
    }
  }
  return found;
}

const lineCounter = (text, first = 1) => (index) => first + (text.slice(0, index).match(/\n/g)?.length ?? 0);

/** The added lines of a `git diff -U0`, one entry per hunk so that a multi-line key stays whole. */
export function addedText(diff) {
  const out = [];
  let file = null;
  let hunk = null;
  let left = 0;
  const close = () => {
    if (hunk?.lines.length) {
      const text = hunk.lines.join("\n");
      out.push({ file, text, lineOf: lineCounter(text, hunk.start) });
    }
    hunk = null;
  };
  for (const line of diff.split("\n")) {
    if (left > 0 && line.startsWith("+")) {
      hunk.lines.push(line.slice(1));
      left -= 1;
      continue;
    }
    const at = /^@@ -\S+ \+(\d+)(?:,(\d+))? @@/.exec(line);
    if (at) {
      close();
      hunk = { start: Number(at[1]), lines: [] };
      left = at[2] === undefined ? 1 : Number(at[2]);
    } else if (line.startsWith("diff --git ")) {
      close();
      file = null;
    } else if (file === null && line.startsWith("+++ ")) {
      file = line.slice(4).replace(/^b\//, "").replace(/\t$/, "");
    }
  }
  close();
  return out;
}

const git = (args, cwd) => execFileSync("git", args, { cwd, encoding: "utf8", maxBuffer: Infinity, stdio: ["ignore", "pipe", "pipe"] });

export function treeText(cwd) {
  return git(["ls-files", "-z"], cwd).split("\0").filter(Boolean).flatMap((file) => {
    let text;
    try { text = readFileSync(join(cwd, file), "utf8"); } catch { return []; } // a submodule, or a link to nothing
    return text.includes("\0") ? [] : [{ file, text, lineOf: lineCounter(text) }];
  });
}

/** Findings the allow list does not cover, and entries for a scanned file that cover nothing in it. */
export function judge(found, allow, files = []) {
  const key = (x) => `${x.file} ${x.fingerprint}`;
  const allowed = new Set(allow.map(key));
  const seen = new Set(found.map(key));
  return {
    open: found.filter((f) => !allowed.has(key(f))),
    stale: allow.filter((a) => !a.why || (files.includes(a.file) && !seen.has(key(a)))),
  };
}

function main() {
  const [mode, rev] = process.argv.slice(2);
  const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
  if (mode !== "--tree" && !(mode === "--since" && rev)) throw new Error("usage: secret-scan.mjs --since <rev> | --tree");
  const files = mode === "--tree"
    ? treeText(root)
    : addedText(git(["-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-renames", "--text", "--diff-filter=d", "-U0", rev, "HEAD", "--"], root));
  const allow = JSON.parse(readFileSync(join(root, ALLOW_FILE), "utf8")).allow;
  const { open, stale } = judge(scan(files), allow, mode === "--tree" ? files.map((f) => f.file) : []);
  for (const f of open) {
    console.log(`${process.env.GITHUB_ACTIONS ? `::error file=${f.file},line=${f.line}::` : "✗ "}${f.file}:${f.line}: looks like a ${f.rule} (fingerprint ${f.fingerprint})`);
  }
  for (const a of stale) console.log(`✗ ${ALLOW_FILE}: the entry for ${a.file} ${a.fingerprint} matches nothing or gives no reason`);
  if (open.length) console.log("A real credential must be revoked at its provider: removing it from the file is not enough.");
  if (!open.length && !stale.length) console.log(`✓ secret-scan: no credential in ${mode === "--tree" ? `${files.length} files` : `the lines added since ${rev}`}`);
  process.exitCode = open.length || stale.length ? 1 : 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { main(); } catch (error) { console.error(String(error.stderr || error.message)); process.exitCode = 2; }
}
