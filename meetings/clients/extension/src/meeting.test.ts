/**
 * Meeting addresses: when a captured tab has left its meeting, and Teams meeting-id lengths — the extension recognises the same 10-17 digit short ids
 * meeting-api and the MCP's link parser accept (parity fact `teams-meeting-id-length`).
 * Pure: no chrome.
 * Run: npx tsx src/meeting.test.ts
 */
import { detectMeeting, hasLeftMeeting } from './meeting.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const id = (n: number): string => '1234567890123456789'.slice(0, n);

for (const n of [10, 15, 16, 17]) {
  for (const url of [
    `https://teams.microsoft.com/meet/${id(n)}?p=abc`,
    `https://teams.live.com/meet/${id(n)}`,
    `https://teams.microsoft.com/v2/?meetingjoin=true#/meet/${id(n)}?p=abc`,
  ]) {
    const got = detectMeeting(url);
    check(`${n} digits → teams ${url}`, got?.platform === 'teams' && got.nativeMeetingId === id(n),
      JSON.stringify(got));
  }
}
for (const n of [9, 18]) {
  for (const url of [
    `https://teams.microsoft.com/meet/${id(n)}`,
    `https://teams.microsoft.com/v2/#/meet/${id(n)}`,
  ]) {
    check(`${n} digits → not a meeting ${url}`, detectMeeting(url) === null,
      JSON.stringify(detectMeeting(url)));
  }
}

// ── a captured tab that went elsewhere ──
for (const [platform, url, left] of [
  ['google_meet', 'https://meet.google.com/abc-defg-hij?authuser=1', false],
  ['google_meet', 'https://meet.google.com/landing', true],
  ['zoom', 'https://app.zoom.us/wc/', false],
  ['zoom', 'https://zoom.us.example.org/wc/1', true],
  ['teams', 'https://teams.cloud.microsoft/', false],
  ['teams', 'https://news.example.org/', true],
  ['youtube', 'https://www.youtube.com/', false],
  ['note', 'https://news.example.org/', false],
  [null, 'https://news.example.org/', false],
] as const) {
  check(`${platform} at ${url} → ${left ? 'left' : 'still there'}`, hasLeftMeeting(platform, url) === left);
}

if (failed) throw new Error(`${failed} check(s) failed`);
console.log('\nall meeting address checks passed');
