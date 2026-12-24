// The lists of folders in .github that nothing else reads: a folder that moves or is added must be in them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { guardTree, REPO } from "./test-tree.mjs";

guardTree();
const read = (path) => readFileSync(join(REPO, path), "utf8");

// Copied into Lite, and left out of the lane on purpose: a change to a web page or the chart does not start it.
const NOT_IN_THE_LANE = ["meetings/clients/dashboard", "meetings/clients/transcript-rendering",
  "meetings/shared/deploy/helm", "meetings/shared/checks"];

test("the Lite lane runs when a folder of meetings that Lite is made of changes", () => {
  const pattern = read(".github/workflows/gates.yml").match(/grep -qE '([^']*shared\/deploy\/lite[^']*)'/)[1];
  const lane = new RegExp(pattern);
  const sources = read("meetings/shared/deploy/lite/Dockerfile.lite").split("\n")
    .filter((line) => line.startsWith("COPY ") && !line.includes("--from="))
    .flatMap((line) => line.split(/\s+/).slice(1, -1)).filter((word) => word.startsWith("meetings/"));
  assert.ok(sources.length > 20, "Dockerfile.lite was not read");
  const missed = sources.filter((path) => !lane.test(`${path}/x`) && !NOT_IN_THE_LANE.some((folder) => path.startsWith(folder)));
  assert.deepEqual(missed, []);
  for (const folder of ["meetings/shared/library", "meetings/shared/deploy/storage"]) assert.match(`${folder}/x.py`, lane);
});

test("dependabot watches every Python project of meetings, and only folders that exist", () => {
  const uv = read(".github/dependabot.yml").split("package-ecosystem: ").find((part) => part.startsWith("uv"));
  const watched = [...uv.matchAll(/^ {6}- \/(\S+)$/gm)].map((m) => m[1]);
  const locks = execFileSync("git", ["ls-files", "meetings/**/uv.lock"], { cwd: REPO, encoding: "utf8" }).trim().split("\n").map(dirname);
  assert.ok(locks.length > 5, "no uv.lock was found");
  assert.deepEqual(locks.filter((folder) => !watched.includes(folder)), []);
  assert.deepEqual(watched.filter((folder) => !existsSync(join(REPO, folder, "uv.lock"))), []);
});

test("the clients job covers every client with a lock file of its own", () => {
  const job = read(".github/workflows/gates.yml").split(/^ {2}(?=[a-z]+:$)/m).find((part) => part.startsWith("clients:"));
  const covered = [...job.matchAll(/working-directory: (\S+)/g)].map((m) => m[1]).sort();
  const locks = execFileSync("git", ["ls-files", "meetings/clients/**/package-lock.json"], { cwd: REPO, encoding: "utf8" }).trim().split("\n").map(dirname);
  assert.deepEqual(covered, locks.sort());
});
