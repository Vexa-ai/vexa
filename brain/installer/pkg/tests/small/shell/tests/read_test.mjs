// read.js answers every case of read_cases.json. The installer's page reader answers the same file (test_same_reading.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { read, seconds } from "../ui/read.js";

const { node, now, cases } = JSON.parse(readFileSync(new URL("./read_cases.json", import.meta.url), "utf8"));
const plain = (v) => JSON.parse(JSON.stringify(v));

for (const c of cases) {
  test(c.name, () => assert.deepEqual(plain(read(c.shape, node, seconds(now))), c.expect));
}

test("a time that does not exist has no value", () => {
  for (const t of ["2026-02-30T00:00:00Z", "2026-01-01T24:00:00Z", "2026-01-01T00:00:00", "2026-01-01", "soon", 5]) {
    assert.equal(seconds(t), undefined, String(t));
  }
});
