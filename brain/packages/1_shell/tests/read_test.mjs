// read.js answers every shared case as brain/installer/pkg/viewread.py does. Run: node --test packages-example/1_shell/tests/
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { read, seconds } from "../ui/read.js";

const { node, now, cases } = JSON.parse(readFileSync(new URL("../../tests/read_cases.json", import.meta.url), "utf8"));
const plain = (v) => JSON.parse(JSON.stringify(v));

for (const c of cases) {
  test(c.name, () => assert.deepEqual(plain(read(c.shape, node, seconds(now))), c.expect));
}

test("a time that does not exist has no value", () => {
  for (const t of ["2026-02-30T00:00:00Z", "2026-01-01T24:00:00Z", "2026-01-01T00:00:00", "2026-01-01", "soon", 5]) {
    assert.equal(seconds(t), undefined, String(t));
  }
});
