#!/usr/bin/env node
// Look for credentials in the text a change adds, or in the whole tree.
//
//   node shared/checks/words/secret-scan.mjs --since <rev>   lines added by each commit after <rev>
//   node shared/checks/words/secret-scan.mjs --tree          every tracked text file
//
// Each rule is a provider's own token shape, long and distinctive enough that ordinary text does not
// match it. A finding names the rule and the place and never prints the value. A string that only
// looks like a credential goes into secret-scan.allow.json with the reason, by file and fingerprint, and by
// commit when only the history holds it.
// Exit 0 clean, 1 on a finding or an allow entry that matches nothing, 2 when the text cannot be read.

import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ALLOW_FILE = "shared/checks/settings/secret-scan.allow.json";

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

/** files: [{ file, commit?, text, lineOf(index) }] → [{ file, commit?, line, rule, fingerprint }] */
export function scan(files) {
  const found = [];
  for (const { file, commit, text, lineOf } of files) {
    for (const [rule, re] of RULES) {
      for (const m of text.matchAll(new RegExp(re.source, "g"))) {
        found.push({ file, ...(commit && { commit }), line: lineOf(m.index), rule, fingerprint: fingerprint(m[0].trim()) });
      }
    }
  }
  return found;
}

const lineCounter = (text, first = 1) => (index) => first + (text.slice(0, index).match(/\n/g)?.length ?? 0);

/**
 * The added lines of `git log -p -U0 --format="commit %H"`, one entry per hunk so that a multi-line key
 * stays whole. A merge's combined diff (`--cc`) has one column per parent; a line is the merge's own when
 * no parent has it.
 */
export function addedText(log) {
  const out = [];
  let commit = null;
  let file = null;
  let hunk = null;
  const close = () => {
    if (hunk?.lines.length) {
      const text = hunk.lines.join("\n");
      out.push({ file, commit, text, lineOf: lineCounter(text, hunk.start) });
    }
    hunk = null;
  };
  for (const line of log.split("\n")) {
    // The header says how many lines of the new file the hunk holds, so text that looks like a header is text.
    if (hunk?.left > 0) {
      const marks = line.slice(0, hunk.parents);
      if (marks.includes("-") || line.startsWith("\\")) continue;
      hunk.left -= 1;
      hunk.line += 1;
      if (/^\++$/.test(marks)) {
        if (!hunk.lines.length) hunk.start = hunk.line - 1;
        hunk.lines.push(line.slice(hunk.parents));
      } else if (hunk.lines.length) {
        const { line: at, left, parents } = hunk;
        close();
        hunk = { start: at, line: at, left, parents, lines: [] };
      }
      continue;
    }
    const at = /^(@@+) .*\+(\d+)(?:,(\d+))? @@+/.exec(line);
    if (at && file !== null) {
      close();
      // Of a hunk that only takes lines out, a combined diff can give the count as -1, written unsigned.
      const count = at[3] === undefined ? 1 : Number(at[3]);
      hunk = { start: Number(at[2]), line: Number(at[2]), left: Number.isSafeInteger(count) ? count : 0, parents: at[1].length - 1, lines: [] };
    } else if (/^commit [0-9a-f]{40,64}$/.test(line)) {
      close();
      commit = line.slice(7);
      file = null;
    } else if (line.startsWith("diff --")) {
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

/** What each commit after `rev` adds, so a credential that a later commit removes is still found. */
export function sinceText(rev, cwd) {
  const log = (...args) => git(["-c", "core.quotePath=false", "log", "-p", "-U0", "--format=commit %H", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--text", ...args, `${rev}..HEAD`, "--"], cwd);
  return [...addedText(log("--no-merges")), ...addedText(log("--merges", "--cc"))];
}

export function treeText(cwd) {
  return git(["ls-files", "-z"], cwd).split("\0").filter(Boolean).flatMap((file) => {
    let text;
    try { text = readFileSync(join(cwd, file), "utf8"); } catch { return []; } // a submodule, or a link to nothing
    return text.includes("\0") ? [] : [{ file, text, lineOf: lineCounter(text) }];
  });
}

/**
 * Findings the allow list does not cover, and entries for a scanned file that cover nothing in it. An entry with a
 * commit covers what that commit added and nothing else, so it says nothing about the file as it is now.
 */
export function judge(found, allow, files = []) {
  const key = (x) => `${x.file} ${x.fingerprint}`;
  const allowed = (f) => allow.some((a) => key(a) === key(f) && (!a.commit || a.commit === f.commit));
  const seen = new Set(found.map(key));
  return {
    open: found.filter((f) => !allowed(f)),
    stale: allow.filter((a) => !a.why || (!a.commit && files.includes(a.file) && !seen.has(key(a)))),
  };
}

function main() {
  const [mode, rev] = process.argv.slice(2);
  const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
  if (mode !== "--tree" && !(mode === "--since" && rev)) throw new Error("usage: secret-scan.mjs --since <rev> | --tree");
  const files = mode === "--tree"
    ? treeText(root)
    : sinceText(rev, root);
  const allow = JSON.parse(readFileSync(join(root, ALLOW_FILE), "utf8")).allow;
  const { open, stale } = judge(scan(files), allow, mode === "--tree" ? files.map((f) => f.file) : []);
  for (const f of open) {
    console.log(`${process.env.GITHUB_ACTIONS ? `::error file=${f.file},line=${f.line}::` : "✗ "}${f.file}:${f.line}: looks like a ${f.rule}${f.commit ? `, added in ${f.commit.slice(0, 12)}` : ""} (fingerprint ${f.fingerprint})`);
  }
  for (const a of stale) console.log(`✗ ${ALLOW_FILE}: the entry for ${a.file} ${a.fingerprint} matches nothing or gives no reason`);
  if (open.length) console.log("A real credential must be revoked at its provider: removing it in a later commit is not enough.");
  if (!open.length && !stale.length) console.log(`✓ secret-scan: no credential in ${mode === "--tree" ? `${files.length} files` : `the lines each commit since ${rev} adds`}`);
  process.exitCode = open.length || stale.length ? 1 : 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { main(); } catch (error) { console.error(String(error.stderr || error.message)); process.exitCode = 2; }
}
