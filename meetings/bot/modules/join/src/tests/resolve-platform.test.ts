/**
 * resolvePlatform reads a Teams link on any Teams web-client host (msteams/auth-redirect.ts
 * TEAMS_HOST_SUFFIXES), teams.cloud.microsoft included, and refuses a look-alike host.
 *
 * Run: npx tsx src/tests/resolve-platform.test.ts
 */

import { resolvePlatform } from '../platforms';

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
}

function platformOf(url: string): string {
  try { return resolvePlatform(url); } catch (e: any) { return `refused: ${e.message}`; }
}

const THREAD = '19:meeting_NzAbCdEf@thread.v2';

for (const [name, url] of [
  ['classic deep link on teams.cloud.microsoft', `https://teams.cloud.microsoft/l/meetup-join/${encodeURIComponent(THREAD)}/0?context=%7b%7d`],
  ['short link with passcode on teams.cloud.microsoft', 'https://teams.cloud.microsoft/meet/2345678901234?p=abc'],
  ['short link on teams.microsoft.com', 'https://teams.microsoft.com/meet/2345678901234?p=abc'],
  ['short link on teams.live.com', 'https://teams.live.com/meet/9300000000021?p=abc'],
]) {
  const got = platformOf(url);
  check(`${name} is teams`, got === 'teams', got);
}

for (const url of [
  'https://teams.cloud.microsoft.evil.example/meet/2345678901234?p=abc',
  'https://evilteams.cloud.microsoft/meet/2345678901234?p=abc',
  'https://teams.cloud.microsoft@evil.example/meet/2345678901234?p=abc',
]) {
  const got = platformOf(url);
  check(`look-alike ${new URL(url).hostname} is refused`, got.startsWith('refused'), got);
}

for (const [url, want] of [
  ['https://meet.google.com/abc-defg-hij', 'google_meet'],
  ['https://zoom.us/j/85000000071?pwd=x', 'zoom'],
  ['https://meet.jit.si/Room', 'jitsi'],
]) {
  const got = platformOf(url);
  check(`${want} unchanged`, got === want, got);
}

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
