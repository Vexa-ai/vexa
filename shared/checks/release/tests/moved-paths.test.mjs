// The table of moved files names only places that exist, and the steps that make it.
// Run: node --test shared/checks/release/tests/moved-paths.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "../../tests/test-tree.mjs";
import { TABLE, byHand, check, fold, follow, gone, places } from "../moved-paths.mjs";

guardTree();

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");

test("every new path in the table exists", () => {
  const text = readFileSync(join(ROOT, TABLE), "utf8");
  assert.ok(places(text).length > 1000);
  assert.deepEqual(check(text, (p) => existsSync(join(ROOT, p))), []);
});

test("a new path that is gone, and a table without one, are findings", () => {
  assert.match(check("| `a` | `b` |\n", () => false)[0], /:1 names b, which does not exist/);
  assert.match(check("| `a` | left: gone |\n", () => true)[0], /nothing was checked/);
});

test("renames are followed to the newest place that exists, over a name that is gone", () => {
  const renames = new Map([["a", ["b"]], ["b", ["c"]], ["c", ["a"]]]);
  assert.deepEqual(follow(renames, "a", (p) => p === "c"), { to: "c", names: ["a", "b", "c"] });
  assert.equal(follow(renames, "a", () => false).to, undefined);
});

test("the hand list answers by any name a file had, and keeps what moved out of a product that left", () => {
  assert.equal(byHand([{ from: "^b$", left: "why" }], ["a", "b"]).left, "why");
  const folders = [{ folder: "old/", left: "why", keep: ["old/kept/"] }];
  assert.equal(gone(folders, "old/x").left, "why");
  assert.equal(gone(folders, "old/kept/x"), undefined);
});

test("a folder takes one row only when each of its files has the same answer", () => {
  const moved = new Map([["a/x", { to: "b/x" }], ["a/d/y", { to: "b/d/y" }]]);
  assert.deepEqual(fold(moved, ["a/x", "a/d/y"]), [["a/", { to: "b/" }]]);
  assert.equal(fold(moved, ["a/x", "a/d/y", "a/stayed"]).length, 2);
  assert.equal(fold(new Map([["a/x", { to: "b/x" }], ["a/y", { left: "why" }]]), ["a/x", "a/y"]).length, 2);
});
