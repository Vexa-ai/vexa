// A forbidden import planted in a package of this tree turns the check red, wherever the package keeps its code.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { sourceOf } from "../service-layouts.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "../../../..");
const CHECK = join(HERE, "../isolation-py.mjs");
const run = (root, mode) => spawnSync(process.execPath, [CHECK, `--mode=${mode}`, `--root=${root}`], { encoding: "utf8" });

const SERVICES = ["meetings/gateway", "meetings/identity", "meetings/meeting-api", "meetings/runtime",
  "meetings/transcription", "meetings/clients/mcp"];
const modulesOf = (service) => sourceOf(service, ROOT).flatMap((dir) => dir.endsWith("/src")
  ? readdirSync(join(ROOT, dir)).filter((n) => existsSync(join(ROOT, dir, n, "__init__.py"))).map((n) => `${dir}/${n}`)
  : [dir]);

/** The services as this tree lays them out, each module an empty package. */
function skeleton(t) {
  const root = mkdtempSync(join(tmpdir(), "vexa-isolation-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const service of SERVICES) {
    mkdirSync(join(root, service), { recursive: true });
    cpSync(join(ROOT, service, "pyproject.toml"), join(root, service, "pyproject.toml"));
    for (const dir of modulesOf(service)) {
      mkdirSync(join(root, dir, "part/tests"), { recursive: true });
      writeFileSync(join(root, dir, "__init__.py"), "");
    }
  }
  return root;
}

for (const service of SERVICES) {
  test(`${service}: a planted import of another service is found, in the code and in its tests`, (t) => {
    const root = skeleton(t);
    const [mine] = modulesOf(service);
    const other = modulesOf(service === "meetings/gateway" ? "meetings/runtime" : "meetings/gateway")[0].split("/").pop();
    for (const mode of ["isolation", "graph", "test-isolation"]) assert.equal(run(root, mode).status, 0, mode);
    writeFileSync(join(root, mine, "part/planted.py"), `from ${other}.deep import thing\n`);
    for (const mode of ["isolation", "graph"]) {
      const answer = run(root, mode);
      assert.equal(answer.status, 1, mode);
      assert.match(answer.stderr, new RegExp(`${mine.split("/").pop()} → ${other}`));
    }
    rmSync(join(root, mine, "part/planted.py"));
    const tests = mine.includes("/src/") ? `${service}/tests` : `${mine}/part/tests`;
    mkdirSync(join(root, tests), { recursive: true });
    writeFileSync(join(root, tests, "test_planted.py"), `import ${other}\n`);
    assert.equal(run(root, "test-isolation").status, 1);
  });
}

test("the Brain and meetings import nothing of each other, in the code and in the tests", (t) => {
  const plant = (file, line, mode, named) => {
    const root = skeleton(t);
    for (const [path, text] of [["brain/broker/pyproject.toml", "[project]\n"], ["brain/broker/vexa_broker/__init__.py", ""],
      ["brain/core/api/server.py", ""], ["brain/installer/pkg/engine.py", "import server\n"]]) {
      mkdirSync(join(root, dirname(path)), { recursive: true });
      writeFileSync(join(root, path), text);
    }
    assert.equal(run(root, mode).status, 0, "without the planted line");
    mkdirSync(join(root, dirname(file)), { recursive: true });
    writeFileSync(join(root, file), `${line}\n`);
    const answer = run(root, mode);
    assert.equal(answer.status, 1, `${file}: ${line}`);
    assert.match(answer.stderr, named);
  };
  const gateway = "meetings/gateway/vexa_gateway";
  for (const mode of ["isolation", "graph"]) {
    plant("brain/core/api/planted.py", "from vexa_gateway.app import create_app", mode, /brain → vexa_gateway/);
    plant("brain/shared/deploy/planted.py", "import vexa_runtime", mode, /brain → vexa_runtime/);
    plant("brain/broker/vexa_broker/planted.py", "import vexa_identity", mode, /vexa_broker → vexa_identity/);
    for (const file of ["brain/installer/pkg/planted.py", "brain/core/api/planted.py", "brain/shared/deploy/planted.py"]) {
      plant(file, "from vexa_broker.main import build_app", mode, /brain → vexa_broker/);
    }
    for (const name of ["pkg", "server", "vexa_broker", "brain"]) plant(`${gateway}/part/planted.py`, `import ${name}`, mode, new RegExp(`vexa_gateway → ${name}`));
  }
  plant("brain/core/tests/test_planted.py", "import vexa_meeting_api", "test-isolation", /brain → vexa_meeting_api/);
  plant(`${gateway}/part/tests/test_planted.py`, "from pkg import engine", "test-isolation", /vexa_gateway → pkg/);
});

test("a proof of the Brain's deployment may start the broker", (t) => {
  const root = skeleton(t);
  for (const [path, text] of [["brain/broker/pyproject.toml", "[project]\n"], ["brain/broker/vexa_broker/__init__.py", ""],
    ["brain/shared/deploy/proofs/planted.py", "from vexa_broker.main import build_app\n"],
    ["brain/shared/deploy/proofs/test/planted_test.py", "from vexa_broker.main import build_app\n"]]) {
    mkdirSync(join(root, dirname(path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  for (const mode of ["isolation", "graph", "test-isolation"]) assert.equal(run(root, mode).status, 0, mode);
});

test("a project whose code the check cannot find is named, not skipped", (t) => {
  const root = skeleton(t);
  mkdirSync(join(root, "meetings/hidden/code"), { recursive: true });
  writeFileSync(join(root, "meetings/hidden/pyproject.toml"), "[project]\n");
  writeFileSync(join(root, "meetings/hidden/code/app.py"), "import vexa_gateway\n");
  const answer = run(root, "isolation");
  assert.equal(answer.status, 1);
  assert.match(answer.stderr, /meetings\/hidden/);
});
