// Unit tests for the batch classifier in release-witness-script.mjs.
// Run: node --test shared/checks/release/tests/release-witness-script.test.mjs   (offline: no gh call)
//
// A pull request that changes what a user meets (a bot module, the dashboard, the browser extension,
// the desktop app) is classed user-visible, so the release asks for a live walk of it.

import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { classify } from "../release-witness-script.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const visibility = (...paths) => classify(paths.map((filename) => ({ filename }))).visibility;

test("a change to any bot module is user-visible", () => {
  assert.equal(visibility("meetings/bot/modules/recording/src/index.ts"), "user-visible");
  assert.equal(visibility("meetings/bot/modules/whisper/src/client.ts"), "user-visible");
  assert.equal(visibility("meetings/bot/modules/gmeet-capture/src/capture.ts"), "user-visible");
  assert.equal(visibility("meetings/bot/modules/join/src/zoom/join.ts"), "user-visible");
  assert.equal(visibility("meetings/bot/src/orchestrator/orchestrator.ts"), "user-visible");
});

test("a change to the dashboard, the transcript it draws, the extension or the desktop app is user-visible", () => {
  assert.equal(visibility("meetings/clients/dashboard/src/app/page.tsx"), "user-visible");
  assert.equal(visibility("meetings/clients/transcript-rendering/src/index.ts"), "user-visible");
  assert.equal(visibility("meetings/clients/extension/src/background.ts"), "user-visible");
  assert.equal(visibility("meetings/desktop/src/desktop.ts"), "user-visible");
});

test("tests alone, other services and checks keep their class", () => {
  assert.notEqual(visibility("meetings/bot/modules/recording/src/tests/chunk.test.ts"), "user-visible");
  assert.equal(visibility("meetings/services/meeting-api/vexa_meeting_api/app.py"), "backend");
  assert.equal(visibility("meetings/clients/python/vexa_slim/cli.py"), "backend");
  assert.equal(visibility("shared/checks/tree/parity.mjs"), "ci-governance");
});

test("run through a symlinked path, the script still runs (and asks for its inputs)", () => {
  const here = dirname(fileURLToPath(import.meta.url));
  const dir = mkdtempSync(join(tmpdir(), "witness-script-"));
  try {
    const link = join(dir, "release-witness-script.mjs");
    symlinkSync(join(here, "..", "release-witness-script.mjs"), link);
    const env = { ...process.env };
    delete env.RELEASE_VERSION; delete env.GITHUB_REPOSITORY;
    const r = spawnSync(process.execPath, [link], { cwd: here, env, encoding: "utf8" });
    assert.equal(r.status, 2, r.stdout + r.stderr);
    assert.match(r.stderr, /RELEASE_VERSION \+ GITHUB_REPOSITORY required/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
