// secret-scan: credentials in added lines and in the tree. Run: node --test shared/checks/secret-scan.test.mjs
// Every sample is assembled at run time, so this file holds no string that looks like a credential.
import assert from "node:assert/strict";
import test from "node:test";

import { RULES, addedText, fingerprint, judge, scan } from "./secret-scan.mjs";
import { guardTree } from "./test-tree.mjs";

guardTree();

const r = (chars, n) => chars.repeat(Math.ceil(n / chars.length)).slice(0, n);
const alnum = "aB3dE5gH7jK9";
const SAMPLES = {
  "private key": `-----BEGIN ${"RSA "}PRIVATE KEY-----\n${r(alnum, 64)}\n${r(alnum, 64)}\n`,
  "age private key": `AGE-SECRET-${"KEY-1"}${r("Q2W3", 58)}`,
  "AWS access key id": `AK${"IA"}${r("Q2W3", 16)}`,
  "GitHub token": `gh${"p_"}${r(alnum, 36)}`,
  "GitLab token": `gl${"pat-"}${r(alnum, 20)}`,
  "Google API key": `AI${"za"}${r(alnum, 35)}`,
  "Google OAuth client secret": `GOC${"SPX-"}${r(alnum, 28)}`,
  "Google refresh token": `1/${"/0"}${r(alnum, 60)}`,
  "Slack token": `xo${"xb-"}${r("1234567890-", 24)}`,
  "Slack webhook": `https://hooks.slack.com/${"services"}/T${r("0AB", 9)}/B${r("0AB", 9)}/${r(alnum, 24)}`,
  "Stripe live key": `sk_${"live_"}${r(alnum, 24)}`,
  "Stripe webhook secret": `wh${"sec_"}${r(alnum, 32)}`,
  "Anthropic key": `sk-${"ant-"}api03-${r(alnum, 40)}`,
  "OpenAI key": `sk-${"proj-"}${r(alnum, 20)}T3Blbk${"FJ"}${r(alnum, 20)}`,
  "OpenRouter key": `sk-${"or-v1-"}${r("0a1b", 64)}`,
  "Groq key": `gs${"k_"}${r(alnum, 52)}`,
  "Hugging Face token": `h${"f_"}${r("aBcD", 34)}`,
  "npm token": `np${"m_"}${r(alnum, 36)}`,
  "PyPI token": `py${"pi-"}AgEIcHlwaS5vcmc${r(alnum, 50)}`,
  "Docker Hub token": `dc${"kr_pat_"}${r(alnum, 27)}`,
  "SendGrid key": `S${"G."}${r(alnum, 22)}.${r(alnum, 43)}`,
  "Telegram bot token": `${r("1234567", 10)}:${"AA"}${r(alnum, 33)}`,
  "DigitalOcean token": `do${"p_v1_"}${r("0a1b", 64)}`,
  "Azure storage key": `Account${"Key="}${r(alnum, 86)}==`,
};
const asFile = (text) => [{ file: "a.txt", text, lineOf: (i) => text.slice(0, i).split("\n").length }];

test("every rule has a sample and finds it", () => {
  assert.deepEqual(Object.keys(SAMPLES).sort(), RULES.map(([name]) => name).sort());
  for (const [rule, sample] of Object.entries(SAMPLES)) {
    const found = scan(asFile(`first line\nvalue = "${sample}"\n`));
    assert.deepEqual(found.map((f) => [f.rule, f.line]), [[rule, 2]], rule);
  }
});

test("ordinary text is not a finding", () => {
  const text = ["sk_test_1234567890abcdefghijkl", "ghp_example", "-----BEGIN PRIVATE KEY-----\n...\n", "AKIA_YOUR_KEY", `sha256:${r("0a1b", 64)}`].join("\n");
  assert.deepEqual(scan(asFile(text)), []);
});

test("only added lines are read, with their line numbers in the new file", () => {
  const secret = SAMPLES["GitHub token"];
  const diff = [
    "diff --git a/x.py b/x.py", "--- a/x.py", "+++ b/x.py",
    "@@ -3 +3 @@", `-old = "${secret}"`, "+new = 1",
    "@@ -9,0 +10,2 @@", "+++ not a header", `+leak = "${secret}"`,
    "diff --git a/y.py b/y.py", "--- a/y.py", "+++ b/y.py", "@@ -0,0 +1 @@", "+fine = 1", "",
  ].join("\n");
  const found = scan(addedText(diff));
  assert.deepEqual(found.map((f) => [f.file, f.line, f.rule]), [["x.py", 11, "GitHub token"]]);
});

test("the allow list covers one value in one file, and must stay true", () => {
  const secret = SAMPLES["Stripe live key"];
  const found = scan(asFile(secret));
  const entry = { file: "a.txt", fingerprint: fingerprint(secret), why: "sample" };
  assert.deepEqual(judge(found, [entry], ["a.txt"]), { open: [], stale: [] });
  assert.equal(judge(found, [{ ...entry, file: "b.txt" }]).open.length, 1);
  assert.equal(judge([], [entry], ["a.txt"]).stale.length, 1);
  assert.equal(judge([], [entry], ["other.txt"]).stale.length, 0);
  assert.equal(judge(found, [{ ...entry, why: "" }], ["a.txt"]).stale.length, 1);
});
