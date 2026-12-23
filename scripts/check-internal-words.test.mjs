/**
 * check-internal-words.test.mjs — the check is green on this tree, sees each shape it claims to
 * see, honours the allow file, and never repeats a supplied expression or the text it matched.
 *
 * Samples are assembled from pieces so that this file does not match the check itself.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { guardTree, REPO } from "./test-tree.mjs";

guardTree();

const SCRIPT = join(REPO, "scripts", "check-internal-words.mjs");
const NO_LIST = { INTERNAL_WORDS: "", INTERNAL_WORDS_FILE: "" };

function run(cwd, env = {}) {
  const r = spawnSync(process.execPath, [SCRIPT], { cwd, encoding: "utf8", env: { ...process.env, ...NO_LIST, ...env } });
  return { code: r.status, out: r.stdout + r.stderr };
}

/** A small git repository holding `files`, removed when the test ends. */
function repo(t, files) {
  const root = mkdtempSync(join(tmpdir(), "internal-words-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const git = (...a) => assert.equal(spawnSync("git", ["-c", "core.hooksPath=/dev/null", ...a], { cwd: root }).status, 0);
  git("init", "-q");
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  git("add", "-A");
  return root;
}

test("this tree is clean", () => {
  const r = run(REPO);
  assert.equal(r.code, 0, r.out);
});

const BAD = {
  "a macOS home directory": ["/Users", "sample", "src/x.py"].join("/"),
  "a Linux home directory": ["/home", "sample", "src/x.py"].join("/"),
  "a home directory as a shell default": "${SRC:-" + ["/home", "sample", "src"].join("/") + "}",
  "a Windows home directory": ["C:", "Users", "sample", "src"].join("\\"),
  "a checkout in a home folder": ["~", "dev", "thing"].join("/"),
  "a host on a private network": ["build-box", "lan"].join("."),
  "a host on an overlay network": ["box", "tail1234", "ts", "net"].join("."),
};
for (const [what, text] of Object.entries(BAD)) {
  test(`finds ${what}`, (t) => {
    const r = run(repo(t, { "a.txt": `first line\nsee ${text} here\n` }));
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /a\.txt:2 /);
  });
}

test("container accounts, placeholders and web routes are not a person's home", (t) => {
  const ok = ["/home/node/app/x", "/home/user/.config/x", "/home/vexa/x", "/Users/you/x", "/home/<name>/x",
    "/home/customer", "https://example.com/home/sample/x", "Plan.lane", "host.docker.internal", "redis.svc.cluster.local"];
  const r = run(repo(t, { "a.txt": ok.join("\n") }));
  assert.equal(r.code, 0, r.out);
});

test("an allowed file and an allowed folder are passed over; the rest of the tree is not", (t) => {
  const bad = BAD["a Linux home directory"];
  const root = repo(t, {
    "one.txt": bad, "kept/two.txt": bad, "kept-not/three.txt": bad,
    "scripts/internal-words.allow.json": JSON.stringify({ allow: { "one.txt": "sample", "kept/": "sample" } }),
  });
  const r = run(root);
  assert.equal(r.code, 1);
  assert.match(r.out, /kept-not\/three\.txt:1/);
  assert.doesNotMatch(r.out, /one\.txt|two\.txt/);
});

test("an allowed place needs a reason", (t) => {
  const r = run(repo(t, { "scripts/internal-words.allow.json": JSON.stringify({ allow: { "a.txt": " " } }) }));
  assert.equal(r.code, 2);
  assert.match(r.out, /no reason/);
});

test("a supplied list is used from the variable, a named file and the git directory, and is not echoed", (t) => {
  const root = repo(t, { "a.txt": "nothing\nthe Zebrafish plan\n" });
  assert.equal(run(root).code, 0);
  const list = "# comment\n\nzebra\\w+\n";
  const outside = mkdtempSync(join(tmpdir(), "internal-words-list-"));
  t.after(() => rmSync(outside, { recursive: true, force: true }));
  writeFileSync(join(outside, "list"), list);
  const results = [run(root, { INTERNAL_WORDS: list }), run(root, { INTERNAL_WORDS_FILE: join(outside, "list") })];
  mkdirSync(join(root, ".git", "info"), { recursive: true });
  writeFileSync(join(root, ".git", "info", "internal-words"), list);
  results.push(run(root));
  for (const r of results) {
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /a\.txt:2 {2}supplied list, line 3/);
    assert.doesNotMatch(r.out, /zebra/i);
  }
});

test("a tracked list, a missing list and a broken expression stop the check without echoing it", (t) => {
  const root = repo(t, { "words.txt": "zebra\n" });
  const tracked = run(root, { INTERNAL_WORDS_FILE: "words.txt" });
  assert.equal(tracked.code, 2);
  assert.match(tracked.out, /tracked by git/);
  assert.equal(run(root, { INTERNAL_WORDS_FILE: join(root, "absent") }).code, 2);
  const broken = run(root, { INTERNAL_WORDS: "ok\nzebra(" });
  assert.equal(broken.code, 2);
  assert.match(broken.out, /line 2 /);
  assert.doesNotMatch(broken.out, /zebra/);
});
