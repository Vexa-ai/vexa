/**
 * Standalone test for buildJitsiMeetingUrl — the URL builder the brick uses
 * before navigating to a Jitsi meeting. Covers the canonical public instance
 * (meet.jit.si), self-hosted deployments, hash-config appending, and the
 * embedder-override-wins rule.
 *
 * Run: npx tsx src/jitsi/tests/url.test.ts
 */

import { buildJitsiMeetingUrl } from '../url';

let passed = 0;
let failed = 0;

function expect(name: string, actual: any, expected: any) {
  if (actual === expected) {
    console.log(`  \x1b[32mPASS\x1b[0m  ${name}`);
    passed++;
  } else {
    console.log(`  \x1b[31mFAIL\x1b[0m  ${name}`);
    console.log(`        expected: ${JSON.stringify(expected)}`);
    console.log(`        actual:   ${JSON.stringify(actual)}`);
    failed++;
  }
}

function expectThrows(name: string, fn: () => any, msgMatch?: string) {
  try {
    fn();
    console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected throw, got value)`);
    failed++;
  } catch (e: any) {
    if (msgMatch && !String(e.message).includes(msgMatch)) {
      console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (wrong message: ${e.message})`);
      failed++;
      return;
    }
    console.log(`  \x1b[32mPASS\x1b[0m  ${name}`);
    passed++;
  }
}

console.log('\n=== buildJitsiMeetingUrl — canonical meet.jit.si ===');

expect(
  'plain room — mutes appended',
  buildJitsiMeetingUrl('https://meet.jit.si/MyRoom'),
  'https://meet.jit.si/MyRoom#config.startWithAudioMuted=true&config.startWithVideoMuted=true',
);

expect(
  'bot name — displayName appended as a quoted, URI-encoded JSON string',
  buildJitsiMeetingUrl('https://meet.jit.si/MyRoom', { botName: 'Vexa Bot' }),
  'https://meet.jit.si/MyRoom#config.startWithAudioMuted=true&config.startWithVideoMuted=true&userInfo.displayName=%22Vexa%20Bot%22',
);

/** The bot's name as Jitsi reads its hash settings: split on '&' and '=', URI-decode, the first "\&" made
 *  "&", curly quotes made straight, then JSON.parse (jitsi-meet's parseURLParams, as its steps are known to us). */
function nameAsJitsiReadsIt(name: string): unknown {
  const hash = new URL(buildJitsiMeetingUrl('https://meet.jit.si/MyRoom', { botName: name })).hash.slice(1);
  const raw = hash.split('&').map((p) => p.split('=')).find(([k]) => k === 'userInfo.displayName')?.[1] ?? '';
  const decoded = decodeURIComponent(raw).replace(/\\&/, '&')
    .replace(/[\u2018\u2019]/g, '\'').replace(/[\u201C\u201D]/g, '"');
  try { return JSON.parse(decoded); } catch { return undefined; }
}
for (const [what, name] of [
  ['quotes, a backslash, "#" and "&"', 'Ann "AI" Notes #1 & co \\ x'],
  ['a backslash right before "&"', 'R\\&D notes'],
  ['curly quotes', 'Ann \u201CAI\u201D \u2018notes\u2019'],
]) expect(`a name with ${what} reads back whole`, nameAsJitsiReadsIt(name), name);

console.log('\n=== buildJitsiMeetingUrl — self-hosted deployments ===');

expect(
  'self-hosted host is preserved (never rewritten)',
  buildJitsiMeetingUrl('https://jitsi.example.org/TeamSync'),
  'https://jitsi.example.org/TeamSync#config.startWithAudioMuted=true&config.startWithVideoMuted=true',
);

expect(
  'room on a sub-path is preserved',
  buildJitsiMeetingUrl('https://example.org/jitsi/TeamSync'),
  'https://example.org/jitsi/TeamSync#config.startWithAudioMuted=true&config.startWithVideoMuted=true',
);

expect(
  'trailing slash on the room is tolerated',
  buildJitsiMeetingUrl('https://meet.jit.si/MyRoom/'),
  'https://meet.jit.si/MyRoom/#config.startWithAudioMuted=true&config.startWithVideoMuted=true',
);

console.log('\n=== buildJitsiMeetingUrl — embedder overrides win ===');

expect(
  'existing hash params are preserved, ours appended',
  buildJitsiMeetingUrl('https://meet.jit.si/MyRoom#config.p2p.enabled=false'),
  'https://meet.jit.si/MyRoom#config.p2p.enabled=false&config.startWithAudioMuted=true&config.startWithVideoMuted=true',
);

expect(
  'an explicit startWithAudioMuted override is NOT duplicated',
  buildJitsiMeetingUrl('https://meet.jit.si/MyRoom#config.startWithAudioMuted=false'),
  'https://meet.jit.si/MyRoom#config.startWithAudioMuted=false&config.startWithVideoMuted=true',
);

expect(
  'an explicit displayName override is NOT duplicated',
  buildJitsiMeetingUrl('https://meet.jit.si/MyRoom#userInfo.displayName=%22Custom%22', { botName: 'Vexa' }),
  'https://meet.jit.si/MyRoom#userInfo.displayName=%22Custom%22&config.startWithAudioMuted=true&config.startWithVideoMuted=true',
);

console.log('\n=== buildJitsiMeetingUrl — negative cases ===');

expectThrows(
  'bare origin without a room — throws',
  () => buildJitsiMeetingUrl('https://meet.jit.si/'),
  'Cannot extract room',
);

expectThrows(
  'bare origin without any path — throws',
  () => buildJitsiMeetingUrl('https://meet.jit.si'),
  'Cannot extract room',
);

expectThrows(
  'not a URL — throws',
  () => buildJitsiMeetingUrl('not a url'),
  'Invalid Jitsi meeting URL',
);

console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
process.exit(failed > 0 ? 1 : 0);
