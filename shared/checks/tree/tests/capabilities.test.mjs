// Tests OF the capability register checker, the instrument gate:capabilities trusts.
//
// Every case but the last runs in a mkdtemp repository with one good row, breaks one thing, and asserts
// that the check goes red naming it. The last case runs against THIS repository: the tip is green.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { appendFileSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkCapabilities, renderPage, writePages, PAGE_PATH, REGISTER_PATH } from "../capabilities.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const ROW = {
  id: "wait-longer", area: "bot", name: "Wait longer in the waiting room", platforms: ["Zoom"], on: "opt-in", setting: "WAIT_LONGER",
  status: "works", code: "bot/wait.py", test: "bot/tests/test_wait.py", docs: "shared/docs/docs/wait.mdx",
};

/** Runs `check(root)` in a repository whose register holds `register`, its pages written from it. */
function inRepo(register, check) {
  const root = mkdtempSync(join(tmpdir(), "capabilities-"));
  try {
    const files = {
      [REGISTER_PATH]: typeof register === "string" ? register : JSON.stringify(register),
      "bot/wait.py": 'os.getenv("WAIT_LONGER")\nFEATURES = {"calls"}\n',
      "bot/tests/test_wait.py": 'ONLY_IN_A_TEST = 1\n',
      "shared/docs/docs/wait.mdx": "ONLY_IN_PROSE\n",
      "README.md": "# x\n\n<!-- capabilities:start (written by shared/checks/tree/capabilities.mjs) -->\n<!-- capabilities:end -->\n\nafter\n",
    };
    for (const [p, body] of Object.entries(files)) {
      mkdirSync(join(root, dirname(p)), { recursive: true });
      writeFileSync(join(root, p), body);
    }
    execFileSync("git", ["init", "-q"], { cwd: root });
    writePages(root);
    return check(root);
  } finally { rmSync(root, { recursive: true, force: true }); }
}
const errorsOf = (register) => inRepo(register, (root) => checkCapabilities(root).errs);
const red = (register, pattern) => {
  const errs = errorsOf(register);
  assert.ok(errs.some((e) => pattern.test(e)), `expected ${pattern}, got ${JSON.stringify(errs)}`);
};

test("one good row is green, and its page and README table are written", () => {
  inRepo([ROW], (root) => {
    assert.deepEqual(checkCapabilities(root), { errs: [], rows: 1, noTest: [], noDocs: [] });
    const page = readFileSync(join(root, PAGE_PATH), "utf8");
    assert.match(page, /\| Wait longer in the waiting room \| Zoom \| Off; turn on with `WAIT_LONGER` \| \[Guide\]\(\/wait\) \|/);
    const readme = readFileSync(join(root, "README.md"), "utf8");
    assert.match(readme, /\| The meeting bot \| 1 \| 0 \|/);
    assert.match(readme, /^# x\n[\s\S]*\nafter\n$/);
  });
});

test("a missing register is red", () => {
  inRepo([ROW], (root) => {
    rmSync(join(root, REGISTER_PATH));
    assert.match(checkCapabilities(root).errs.join(), /is missing/);
  });
});

test("an empty register is red, in every shape of empty", () => {
  red([], /lists no ability/);
  red("{}", /lists no ability/);
  red("", /is not JSON/);
});

test("an id used twice is red", () => red([ROW, { ...ROW }], /wait-longer: id is used twice/));

test("a code, test or guide path that is a folder is red: it would stay when its files go", () => {
  red([{ ...ROW, code: "bot" }], /code must name a file, not a folder: bot/);
  red([{ ...ROW, code: "." }], /code must name a file/);
  red([{ ...ROW, test: "bot/tests" }], /test must name a file/);
});

test("a code, test or guide path that does not exist is red", () => {
  red([{ ...ROW, code: "bot/gone.py" }], /code path does not exist: bot\/gone\.py/);
  red([{ ...ROW, test: "bot/tests/gone.py" }], /test path does not exist/);
  red([{ ...ROW, docs: "shared/docs/docs/gone.mdx" }], /docs path does not exist/);
});

test("a row with no code, a path out of the tree, or a guide outside the docs site is red", () => {
  red([{ ...ROW, code: null }], /code must be a path/);
  red([{ ...ROW, code: "../elsewhere.py" }], /code must be a path/);
  red([{ ...ROW, docs: "bot/wait.py" }], /docs must be a page under/);
});

test("a setting that the code never names is red; prose and tests do not count", () => {
  red([{ ...ROW, setting: "NOT_THERE" }], /setting NOT_THERE occurs nowhere/);
  red([{ ...ROW, setting: "WAIT" }], /setting WAIT occurs nowhere/);
  red([{ ...ROW, setting: "ONLY_IN_PROSE" }], /ONLY_IN_PROSE occurs nowhere/);
  red([{ ...ROW, setting: "ONLY_IN_A_TEST" }], /ONLY_IN_A_TEST occurs nowhere/);
});

test("both halves of a `NAME: value` setting must be in the code", () => {
  assert.deepEqual(errorsOf([{ ...ROW, setting: "WAIT_LONGER: calls" }]), []);
  red([{ ...ROW, setting: "WAIT_LONGER: nothing" }], /setting nothing occurs nowhere/);
});

test("a value outside its list is red", () => {
  red([{ ...ROW, area: "kitchen" }], /area is "kitchen"/);
  red([{ ...ROW, on: "sometimes" }], /on is "sometimes"/);
  red([{ ...ROW, status: "coming" }], /status is "coming"/);
  red([{ ...ROW, platforms: ["Skype"] }], /platform "Skype"/);
  red([{ ...ROW, platforms: "Zoom" }], /platforms must be a list/);
});

test("a missing field, an unknown field and a name that would break the table are red", () => {
  const { test: _, ...short } = ROW;
  red([short], /test is missing/);
  red([{ ...ROW, branch: "x" }], /unknown field branch/);
  red([{ ...ROW, name: "a | b" }], /name must be one plain line/);
  red([null], /row 1 is not an object/);
});

test("a stale page, a stale README table and lost markers are red", () => {
  inRepo([ROW], (root) => {
    appendFileSync(join(root, PAGE_PATH), "by hand\n");
    assert.match(checkCapabilities(root).errs.join(), /capabilities\.mdx is not what the register writes/);
  });
  inRepo([ROW], (root) => {
    writeFileSync(join(root, REGISTER_PATH), JSON.stringify([ROW, { ...ROW, id: "second" }]));
    const errs = checkCapabilities(root).errs;
    assert.equal(errs.length, 2);
    assert.match(errs[1], /table in README\.md is not what the register writes/);
  });
  inRepo([ROW], (root) => {
    writeFileSync(join(root, "README.md"), "# x\n");
    assert.match(checkCapabilities(root).errs.join(), /has lost the .* markers/);
    assert.match(writePages(root).join(), /has lost the .* markers/);
  });
});

test("a row that names no test and does not say so is red", () => {
  red([{ ...ROW, test: null }], /wait-longer: test must be a path from the repository root, or "no test"/);
  red([{ ...ROW, test: "" }], /test must be a path/);
  red([{ ...ROW, code: "no test" }], /code path does not exist/);
});

test("a row that says it has no test, or has no guide, is green, counted, and marked on the page", () => {
  inRepo([{ ...ROW, test: "no test", docs: null }], (root) => {
    assert.match(readFileSync(join(root, PAGE_PATH), "utf8"), /\| Wait longer in the waiting room \(\*no test\*\) \|/);
    assert.deepEqual(checkCapabilities(root), { errs: [], rows: 1, noTest: ["wait-longer"], noDocs: ["wait-longer"] });
  });
});

test("the page says how each kind of ability is turned on, and marks the experimental ones", () => {
  const page = renderPage([
    { ...ROW, on: "always", setting: null }, { ...ROW, on: "always" }, { ...ROW, on: "default" },
    { ...ROW, on: "opt-in", setting: null, status: "experimental" },
  ]);
  for (const cell of ["| Always |", "| Always, `WAIT_LONGER` |", "| On; change with `WAIT_LONGER` |", "| When you set it up |", "(*experimental*)"])
    assert.ok(page.includes(cell), `${cell} not on the page`);
});

test("a community ability is marked on the page, and must be off until it is turned on", () => {
  assert.match(renderPage([{ ...ROW, community: true }]), /\| Wait longer in the waiting room \(\*community-contributed\*\) \|/);
  assert.deepEqual(errorsOf([{ ...ROW, community: true }]), []);
  red([{ ...ROW, community: "yes" }], /community is true, or left out/);
  for (const on of ["always", "default"]) red([{ ...ROW, on, community: true }], /a community ability must be opt-in/);
});

test("this repository: every row holds, and the page and README are fresh", () => {
  const { errs, rows } = checkCapabilities(REPO);
  assert.deepEqual(errs, []);
  assert.ok(rows > 0);
});
