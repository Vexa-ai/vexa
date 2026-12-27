import { test } from "node:test";
import assert from "node:assert/strict";
import { judgeMintOutput, judgeRepoLinks } from "../docs-links.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

test("a page that does not compile fails the gate even though mint exits 0", () => {
  const out = "Unable to parse minutes/meetings.mdx - 330:12: Expected a closing tag for `<ext>`\nchecking for broken links...\nsuccess no broken links found";
  const errs = judgeMintOutput(0, out);
  assert.ok(errs.some((e) => /do not compile/.test(e)));
  assert.ok(errs.some((e) => /minutes\/meetings\.mdx/.test(e)));
});

test("a run that ends without the success line fails the gate", () => {
  assert.ok(judgeMintOutput(0, "checking for broken links...\n").length > 0);
});

test("a broken link (non-zero exit) fails the gate", () => {
  assert.ok(judgeMintOutput(1, "found 1 broken link in 1 file\nminutes/x.mdx\n ⎿ /nowhere").length > 0);
});

test("a clean run passes", () => {
  assert.deepEqual(judgeMintOutput(0, "checking for broken links...\nsuccess no broken links found\n"), []);
});

const repo = "https://github.com/Vexa-ai/vexa";
const judged = (text) => judgeRepoLinks([{ path: "a.mdx", text }], (p) => p === "here.md" || p === "dir", "0.15.0");

test("a link to a file of this tree passes, at main, at this release and at a coming one", () => {
  assert.deepEqual(judged(`[a](${repo}/blob/main/here.md#part) [b](${repo}/tree/v0.15.0/dir/)\n[c](${repo}/blob/v0.16.0/here.md)`), []);
});

test("a link to a file this tree does not hold fails, with its line", () => {
  assert.match(judged(`x\n[a](${repo}/blob/v0.15.0/gone.md)`)[0], /^a\.mdx:2 .*v0\.15\.0\/gone\.md/);
  assert.equal(judged(`[a](${repo}/tree/main/gone)`).length, 1);
});

test("a link to a release candidate is judged as one to its release", () => {
  const at = (text) => judgeRepoLinks([{ path: "a.mdx", text }], (p) => p === "here.md", "1.0.0-rc.1");
  assert.deepEqual(at(`[a](${repo}/blob/v1.0.0-rc.1/here.md) [b](${repo}/blob/v0.15.0-rc.2/docs/old.md)`), []);
  assert.equal(at(`[a](${repo}/blob/v1.0.0-rc.1/gone.md)`).length, 1);
  assert.match(at(`[a](${repo}/blob/v1.0.0-beta/here.md)`)[0], /neither main nor a release tag/);
});

test("the tree of an older release is not this one's to answer for", () => {
  assert.deepEqual(judged(`[a](${repo}/blob/v0.12.28/docs/old.md)`), []);
});

test("a link to any other branch fails", () => {
  assert.equal(judged(`[a](${repo}/blob/some-branch/here.md)`).length, 1);
});
