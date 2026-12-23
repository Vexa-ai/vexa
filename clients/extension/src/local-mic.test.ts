/**
 * L2 — the microphone on Zoom and Teams is opt-in. Pure: no chrome.
 * Run: npx tsx src/local-mic.test.ts
 */
import { hasOptInMic, micAllowed } from './local-mic.js';

let failed = 0;
const check = (name: string, cond: boolean): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}`);
  if (!cond) failed++;
};

for (const p of ['zoom', 'teams']) {
  check(`${p}: never set → closed`, !micAllowed(p, undefined));
  check(`${p}: switched off → closed`, !micAllowed(p, false));
  check(`${p}: a malformed value → closed`, !micAllowed(p, 'true') && !micAllowed(p, 1));
  check(`${p}: switched on → open`, micAllowed(p, true));
}
for (const p of ['youtube', 'note', 'google_meet', null, undefined]) {
  check(`${p}: not governed by the switch`, !hasOptInMic(p) && !micAllowed(p, true));
}

if (failed) { console.error(`\n❌ local-mic: ${failed} check(s) failed.`); process.exit(1); }
console.log('\n✅ local-mic: the microphone opens on Zoom and Teams only when switched on.');
