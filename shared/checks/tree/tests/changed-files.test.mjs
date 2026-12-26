// changed-files: syntax and undefined names in what a change touches.
// Run: node --test shared/checks/tree/tests/changed-files.test.mjs   (needs git, bash and uv)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { changedFiles, check } from "../changed-files.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

function repo(t, files) {
  const dir = mkdtempSync(join(tmpdir(), "changed-files-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const env = { ...process.env, GIT_CONFIG_GLOBAL: "/dev/null", GIT_CONFIG_NOSYSTEM: "1", GIT_AUTHOR_NAME: "a", GIT_AUTHOR_EMAIL: "a@example.com", GIT_COMMITTER_NAME: "a", GIT_COMMITTER_EMAIL: "a@example.com" };
  const git = (...args) => execFileSync("git", args, { cwd: dir, env, encoding: "utf8" });
  const commit = (changes) => {
    for (const [name, text] of Object.entries(changes)) writeFileSync(join(dir, name), text);
    git("add", "-A");
    git("commit", "-qm", "c", "--no-verify");
  };
  git("init", "-q");
  commit(files);
  return { dir, commit };
}

test("a file that does not parse fails, by kind, with its line", async (t) => {
  const r = repo(t, { "keep.py": "x = 1\n" });
  r.commit({
    "a.py": "def f(:\n    pass\n", "b.mjs": "const a = 1;\nconst = 2;\n", "c.ts": "type T = {\n  a: ;\n};\n",
    "d.json": "{ \"a\": 1, }\n", "e.sh": "if true; then\n", "tool": "#!/usr/bin/env bash\nfor x in; do\n",
    "tsconfig.json": "{ /* a comment */ }\n", "ok.tsx": "export const A = (p: { n: number }) => <b>{p.n}</b>;\n",
  });
  const { errors } = await check("HEAD~1", r.dir);
  assert.deepEqual([...new Set(errors.map((e) => e.file))].sort(), ["a.py", "b.mjs", "c.ts", "d.json", "e.sh", "tool"]);
  assert.equal(errors.find((e) => e.file === "b.mjs").line, 2);
});

test("a name nothing defines fails; one that was already there does not", async (t) => {
  const old = "def f():\n    return missing_before\n";
  const r = repo(t, { "a.py": old, "b.py": "def g():\n    return 1\n" });
  r.commit({ "a.py": `${old}\n\ndef h():\n    return missing_now\n`, "b.py": "def g():\n    return helper()\n" });
  const { errors } = await check("HEAD~1", r.dir);
  assert.deepEqual(errors.map((e) => [e.file, e.line, /`(\w+)`/.exec(e.message)[1]]), [["a.py", 6, "missing_now"], ["b.py", 2, "helper"]]);
});

test("a moved file is compared with what it was", async (t) => {
  const r = repo(t, { "old.py": "def f():\n    return missing_before\n\n\nVALUE = [1, 2, 3, 4, 5, 6]\n" });
  renameSync(join(r.dir, "old.py"), join(r.dir, "new.py"));
  r.commit({});
  assert.deepEqual(changedFiles("HEAD~1", r.dir), [{ file: "new.py", was: "old.py" }]);
  assert.deepEqual((await check("HEAD~1", r.dir)).errors, []);
});

test("a conflict marker fails in any text file, and a heading's underline does not", async (t) => {
  const marker = (c, side) => `${c.repeat(7)} ${side}`;
  const r = repo(t, { "keep.py": "x = 1\n" });
  r.commit({
    "page.md": ["a", marker("<", "HEAD"), "b", "=======", "c", marker(">", "main"), ""].join("\n"),
    "ok.md": "Heading\n=======\n\n    <<<<<<<\n", "image.bin": `\0\n${marker("<", "HEAD")}\n`,
  });
  const { errors } = await check("HEAD~1", r.dir);
  assert.deepEqual(errors.map((e) => [e.file, e.line]), [["page.md", 2], ["page.md", 6]]);
});
