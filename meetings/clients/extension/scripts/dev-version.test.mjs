// Every part of a dev build's manifest version is one Chrome accepts: digits, no leading zero.
// Run: node scripts/dev-version.test.mjs
import { devVersion } from './dev-version.mjs';

let failed = 0;
const check = (name, cond, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const valid = (v) => v.split('.').every((p) => /^(0|[1-9]\d*)$/.test(p) && Number(p) <= 65535);

for (const [label, at, want] of [
  ['00:05:09 on 24 Dec', new Date(2026, 11, 24, 0, 5, 9), '0.1224.5.9'],
  ['00:00:00 on 1 Jan', new Date(2026, 0, 1, 0, 0, 0), '0.101.0.0'],
  ['13:07:42 on 3 Mar', new Date(2026, 2, 3, 13, 7, 42), '0.303.1307.42'],
  ['23:59:59 on 31 Dec', new Date(2026, 11, 31, 23, 59, 59), '0.1231.2359.59'],
]) {
  const v = devVersion(at);
  check(`${label} → ${want}`, v === want, v);
  check(`${label}: every part is valid`, valid(v), v);
}

if (failed) { console.error(`\n❌ dev-version: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ dev-version: every part of the version is valid at any hour.');
