/**
 * schema-digest.test.mjs — gate:db-schema reads a table's indexes and constraints as well as its columns.
 *
 * Each test edits this file's own copy of the checkout (test-tree.mjs `sandboxTree`) and runs the real gate on it.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { guardTree, sandboxTree } from "../../tests/test-tree.mjs";

guardTree();
const ROOT = sandboxTree();

function dbSchema() {
  try {
    return { green: true, out: execFileSync("node", [join(ROOT, "shared", "checks", "gates.mjs"), "db-schema"], { cwd: ROOT, encoding: "utf8" }) };
  } catch (e) {
    return { green: false, out: `${e.stdout || ""}${e.stderr || ""}` };
  }
}

function withEdited(relPath, find, repl, fn) {
  const abs = join(ROOT, relPath);
  const orig = readFileSync(abs, "utf8");
  const edited = orig.replace(find, repl);
  assert.notEqual(edited, orig, `fixture setup: ${find} not found in ${relPath}`);
  writeFileSync(abs, edited);
  try { return fn(); } finally { writeFileSync(abs, orig); }
}

test("the committed tree matches its seal", () => {
  const r = dbSchema();
  assert.ok(r.green, r.out);
});

test("an index whose unique flag is dropped reds the gate", () => {
  withEdited("meetings/identity/vexa_identity/schema/models.py",
    'Index("ux_api_tokens_token_hash", "token_hash", unique=True,', 'Index("ux_api_tokens_token_hash", "token_hash",', () => {
      const r = dbSchema();
      assert.equal(r.green, false, r.out);
      assert.match(r.out, /api_tokens\.__table_args__/);
    });
});

test("a SQLite index that is dropped reds the gate", () => {
  withEdited("meetings/credential-broker/src/credential_broker/metadata.py",
    "CREATE INDEX IF NOT EXISTS sensor_grants_by_person ON sensor_grants(actor, connection);", "", () => {
      const r = dbSchema();
      assert.equal(r.green, false, r.out);
      assert.match(r.out, /sensor_grants\.__indexes__/);
    });
});

test("an annotated __table_args__ is read as a plain one", () => {
  withEdited("meetings/identity/vexa_identity/schema/models.py",
    '__table_args__ = (\n        # Built after the convergence commits', '__table_args__: tuple = (\n        # Built after the convergence commits', () => {
      assert.ok(dbSchema().green, "the same arguments, annotated, are the same seal");
      withEdited("meetings/identity/vexa_identity/schema/models.py",
        'Index("ux_api_tokens_token_hash", "token_hash", unique=True,', 'Index("ux_api_tokens_token_hash", "token_hash",', () => {
          const r = dbSchema();
          assert.equal(r.green, false, r.out);
          assert.match(r.out, /api_tokens\.__table_args__/);
        });
    });
});

test("a SQLite table constraint that is added reds the gate", () => {
  withEdited("meetings/credential-broker/src/credential_broker/metadata.py",
    "created REAL NOT NULL, expires REAL NOT NULL, revoked REAL NOT NULL DEFAULT 0, issued_via TEXT NOT NULL DEFAULT '');",
    "created REAL NOT NULL, expires REAL NOT NULL, revoked REAL NOT NULL DEFAULT 0, issued_via TEXT NOT NULL DEFAULT '', UNIQUE (actor, connection));", () => {
      const r = dbSchema();
      assert.equal(r.green, false, r.out);
      assert.match(r.out, /sensor_grants\.__create__/);
    });
});
