/**
 * internal-words.test.mjs — the check is green on this tree, sees each shape it claims to
 * see, honours the allow file, and never repeats a supplied expression or the text it matched.
 *
 * Samples are assembled from pieces so that this file does not match the check itself.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { guardTree, REPO } from "../../tests/test-tree.mjs";

guardTree();

const SCRIPT = join(REPO, "shared", "checks", "words", "internal-words.mjs");
const NO_LIST = { INTERNAL_WORDS: "", INTERNAL_WORDS_FILE: "" };

/** Check the repository at `root`, from a working folder that is not in it. */
function run(root, env = {}, cwd = tmpdir()) {
  const r = spawnSync(process.execPath, [SCRIPT, "--root", root], { cwd, encoding: "utf8", env: { ...process.env, ...NO_LIST, ...env } });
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

test("with no --root it checks its own repository, wherever it is run from", () => {
  const r = spawnSync(process.execPath, [SCRIPT], { cwd: tmpdir(), encoding: "utf8", env: { ...process.env, ...NO_LIST } });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  const read = Number(/(\d+) files read/.exec(r.stdout)?.[1]);
  assert.ok(read > 100, r.stdout);
  assert.match(r.stdout, /no supplied list: only the built-in shapes were checked/);
});

test("a run that reads no file stops instead of passing", (t) => {
  const r = run(repo(t, {}));
  assert.equal(r.code, 2, r.out);
  assert.match(r.out, /nothing was checked/);
});

test("a folder outside any repository stops the check", (t) => {
  const bare = mkdtempSync(join(tmpdir(), "internal-words-bare-"));
  t.after(() => rmSync(bare, { recursive: true, force: true }));
  const r = run(bare, { GIT_CEILING_DIRECTORIES: dirname(bare) });
  assert.equal(r.code, 2, r.out);
});

test("every allowed place exists", () => {
  const { allow } = JSON.parse(readFileSync(join(REPO, "shared", "checks", "settings", "internal-words.allow.json"), "utf8"));
  const gone = Object.keys(allow).filter((p) => !existsSync(join(REPO, p)));
  assert.deepEqual(gone, [], "remove the entries of paths that left the tree");
});

const BAD = {
  "a macOS home directory": ["/Users", "sample", "src/x.py"].join("/"),
  "a Linux home directory": ["/home", "sample", "src/x.py"].join("/"),
  "a home directory as a shell default": "${SRC:-" + ["/home", "sample", "src"].join("/") + "}",
  "a Windows home directory": ["C:", "Users", "sample", "src"].join("\\"),
  "a checkout in a home folder": ["~", "dev", "thing"].join("/"),
  "a host on a private network": ["build-box", "lan"].join("."),
  "a host on an overlay network": ["box", "tail1234", "ts", "net"].join("."),
  "a meeting code that is not invented": ["qzk", "ptwm", "xvb"].join("-"),
  "a Zoom meeting number that is not invented": ["https://zoom.us/j", "93518427" + "365"].join("/"),
  "a Teams meeting number that is not invented": ["https://teams.microsoft.com/meet", "2847" + "61935082417"].join("/"),
  "a meeting number given as a field": '"native_meeting_id": "' + "2847" + '61935082417"',
  "a meeting passcode that is not invented": ["https://zoom.us/j/85000000071?pwd", "Qm7Rk2Lx" + "9Vb4Tz"].join("="),
  "a Teams passcode that is not invented": ["https://teams.microsoft.com/meet/123456789012345?p", "Hq8Zr3" + "Kw5Ld"].join("="),
  "a record number in prose": ["meeting", "48213"].join(" "),
  "a record number in the 90001-90009 range": ["row", "90006"].join(" "),
  "a deployment revision": ["stage", "rev", "12"].join(" "),
  "a ruling cited by who made it": ["owner", "ruling"].join(" "),
  "a planning document's section": ["PRD", "decision", "7"].join(" "),
};
for (const [what, text] of Object.entries(BAD)) {
  test(`finds ${what}`, (t) => {
    const r = run(repo(t, { "a.txt": `first line\nsee ${text} here\n` }));
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /a\.txt:2 /);
  });
}

test("container accounts, placeholders and web routes are not a person's home", (t) => {
  const ok = ["https://meet.example/abc-defg-hij", "aaa-bbbb-ccc", "xyz-wxyz-abc", "one-file-per", "meeting 12",
    "the owner's decision", "/home/node/app/x", "/home/user/.config/x", "/home/vexa/x", "/Users/you/x", "/home/<name>/x",
    "/home/customer", "https://example.com/home/sample/x", "Plan.lane", "host.docker.internal", "redis.svc.cluster.local",
    "https://zoom.us/j/85000000071?pwd=TESTPASSCODE.1", "https://us05web.zoom.us/j/81234567890?pwd=abc123",
    "https://teams.microsoft.com/meet/123456789012345?p=${PASSCODE}", "https://teams.live.com/meet/1234567890123?p=AbCdEf",
    "https://zoom.us/w/98765432101?pwd=placeholder-pwd", '"native_meeting_id":"900000000101"', "native_meeting_id='12345678901234'",
    "https://example.com/list?p=2&password=reset", "https://zoom.us/docs/sdk?p=overview-of-the-client",
    "sha512-q0Zy8dH3ZoomTeams93518427365=="];
  const r = run(repo(t, { "a.txt": ok.join("\n") }));
  assert.equal(r.code, 0, r.out);
});

test("an allowed file and an allowed folder are passed over; the rest of the tree is not", (t) => {
  const bad = BAD["a Linux home directory"];
  const root = repo(t, {
    "one.txt": bad, "kept/two.txt": bad, "kept-not/three.txt": bad,
    "shared/checks/settings/internal-words.allow.json": JSON.stringify({ allow: { "one.txt": "sample", "kept/": "sample" } }),
  });
  const r = run(root);
  assert.equal(r.code, 1);
  assert.match(r.out, /kept-not\/three\.txt:1/);
  assert.doesNotMatch(r.out, /one\.txt|two\.txt/);
});

test("an allowed place needs a reason", (t) => {
  const r = run(repo(t, { "shared/checks/settings/internal-words.allow.json": JSON.stringify({ allow: { "a.txt": " " } }) }));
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
