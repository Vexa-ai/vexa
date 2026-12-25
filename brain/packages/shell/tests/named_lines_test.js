const assert = require("node:assert/strict");
const { namedLines } = require("../ui/compose.js");
const first = { key: "11111111-1111-4111-8111-111111111111", name: "Tom Wéller" };
const second = { key: "22222222-2222-4222-8222-222222222222", name: first.name };
const line = "Tom Wéller — CEO and founder (company site)";
assert.deepEqual(namedLines([line], [first, first]), [
  { id: first.key, name: first.name, role: "CEO and founder", source: "company site" }
]);
assert.equal(namedLines([" TOM   Wéller – COO"], [first])[0].id, first.key);
assert.equal(namedLines([line], [first, second, first])[0].id, null);
assert.equal(namedLines([line], [{ ...first, key: "invalid" }])[0].id, null);
assert.equal(namedLines(["Tom — COO"], [first])[0].id, null);
assert.equal(namedLines([line])[0].role, "CEO and founder");
assert.deepEqual(namedLines(null, [first]), []);
