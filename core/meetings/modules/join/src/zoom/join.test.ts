/**
 * Standalone test for buildZoomWebClientUrl — the URL parser the brick uses
 * before navigating to a Zoom meeting. Covers v0.10.5 white-label / enterprise
 * portal support (LFX, AWS Chime, Bloomberg, etc.).
 *
 * Run: npx tsx src/zoom/join.test.ts
 */

import { buildZoomWebClientUrl } from './join';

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

console.log('\n=== buildZoomWebClientUrl — canonical Zoom URLs ===');

expect(
  'us05web subdomain',
  buildZoomWebClientUrl('https://us05web.zoom.us/j/85173157171?pwd=secret'),
  'https://app.zoom.us/wc/85173157171/join?pwd=secret',
);

expect(
  'plain zoom.us',
  buildZoomWebClientUrl('https://zoom.us/j/84335626851?pwd=abc123'),
  'https://app.zoom.us/wc/84335626851/join?pwd=abc123',
);

expect(
  'no passcode',
  buildZoomWebClientUrl('https://zoom.us/j/84335626851'),
  'https://app.zoom.us/wc/84335626851/join',
);

expect(
  'already web client URL — passthrough',
  buildZoomWebClientUrl('https://app.zoom.us/wc/85173157171/join?pwd=secret'),
  'https://app.zoom.us/wc/85173157171/join?pwd=secret',
);

expect(
  'events.zoom.us — passthrough',
  buildZoomWebClientUrl('https://events.zoom.us/ejl/AbCdEf123'),
  'https://events.zoom.us/ejl/AbCdEf123',
);

console.log('\n=== buildZoomWebClientUrl — host start links and other canonical paths (prod 3–10 Dec: /s/ 14/wk) ===');

expect(
  'host start link /s/<id> — joined as a guest on the web client',
  buildZoomWebClientUrl('https://us06web.zoom.us/s/81111111116'),
  'https://app.zoom.us/wc/81111111116/join',
);

expect(
  'host start link with zak — the host token is never forwarded',
  buildZoomWebClientUrl('https://us06web.zoom.us/s/81111111116?zak=eyJ0eXAiOiJKV1QiLCJzdiI6IjAwMDAwMSJ9.fake'),
  'https://app.zoom.us/wc/81111111116/join',
);

expect(
  'start link that carries pwd — pwd kept, zak dropped',
  buildZoomWebClientUrl('https://zoom.us/s/81111111116?zak=fake.zak&pwd=abc123'),
  'https://app.zoom.us/wc/81111111116/join?pwd=abc123',
);

expect(
  'webinar /w/<id> — pwd and the attendee tk kept',
  buildZoomWebClientUrl('https://us02web.zoom.us/w/81234567890?tk=attendeeTok.1&pwd=webpw'),
  'https://app.zoom.us/wc/81234567890/join?pwd=webpw&tk=attendeeTok.1',
);

expect(
  '/j/<id> with extra tracking params — only pwd survives',
  buildZoomWebClientUrl('https://us05web.zoom.us/j/85173157171?pwd=secret&from=addon&uname=Someone'),
  'https://app.zoom.us/wc/85173157171/join?pwd=secret',
);

expect(
  'host meeting page /meetings/<id>/invitations — the id it carries is joined',
  buildZoomWebClientUrl('https://us06web.zoom.us/meetings/81222222227/invitations'),
  'https://app.zoom.us/wc/81222222227/join',
);

expect(
  'web client link carrying zak — passthrough without the zak',
  buildZoomWebClientUrl('https://app.zoom.us/wc/85173157171/join?pwd=secret&zak=fake.zak'),
  'https://app.zoom.us/wc/85173157171/join?pwd=secret',
);

expect(
  'zoomgov /j/<id> — the gov web client, not the Workplace-app launcher page',
  buildZoomWebClientUrl('https://www.zoomgov.com/j/1600000007?pwd=gov1'),
  'https://www.zoomgov.com/wc/1600000007/join?pwd=gov1',
);

expectThrows(
  'registration link /meeting/register/<token> — no meeting ID, throws',
  () => buildZoomWebClientUrl('https://us06web.zoom.us/meeting/register/AbCdEfGhIjKlMnOpQrStUv'),
  'Cannot extract meeting ID',
);

expectThrows(
  'personal link /my/<name> — no meeting ID, throws',
  () => buildZoomWebClientUrl('https://zoom.us/my/example.room'),
  'Cannot extract meeting ID',
);

console.log('\n=== buildZoomWebClientUrl — white-label portals ===');

// The exact URL the user reported. We deliberately do NOT rewrite it —
// the LFX portal often shows an extra page (T&C / guest-name confirm /
// captcha) before redirecting to Zoom, and a human VNC'd into the bot's
// browser needs to be able to click through it. Canonical zoom.us paths
// stay rewritten because they have no portal layer.
// LFX (#1261): its page has no Zoom name field, so the bot sat 300 s on `#input-for-name` and failed
// 11/11 for one recurring meeting. The ID is in /meeting/<digits>; the `password=<uuid>` is an LFX
// token, NOT the Zoom passcode, so it is dropped — the passcode comes in botConfig.passcode (meeting-api
// refuses an LFX link without one) and is typed into Zoom's passcode field.
const LFX_URL =
  'https://zoom-lfx.platform.linuxfoundation.org/meeting/96088138284?password=0f6c1d2e-1111-2222-3333-444455556666';

expect(
  'LFX zoom-portal — rewritten to the web client, LFX password token dropped',
  buildZoomWebClientUrl(LFX_URL),
  'https://app.zoom.us/wc/96088138284/join',
);

expectThrows(
  'LFX link with no numeric meeting id — throws',
  () => buildZoomWebClientUrl('https://zoom-lfx.platform.linuxfoundation.org/meetings/kubernetes'),
  'Cannot extract meeting ID',
);

expect(
  'corporate subdomain (amazon.zoom.us with /j/) — canonical wins',
  buildZoomWebClientUrl('https://amazon.zoom.us/j/85173157171?pwd=corp'),
  'https://app.zoom.us/wc/85173157171/join?pwd=corp',
);

expect(
  'white-label /m/ path — passthrough',
  buildZoomWebClientUrl('https://corp.example.com/m/85173157171?password=xyz'),
  'https://corp.example.com/m/85173157171?password=xyz',
);

expect(
  'other white-label without passcode — passthrough',
  buildZoomWebClientUrl('https://portal.example.org/meeting/96088138284'),
  'https://portal.example.org/meeting/96088138284',
);

expect(
  'tricky: zoom-lfx.platform.linuxfoundation.org is NOT *.zoom.us',
  // Substring "zoom" in hostname — must NOT count as canonical
  buildZoomWebClientUrl('https://zoom-something.example.com/meeting/96088138284'),
  'https://zoom-something.example.com/meeting/96088138284',
);

console.log('\n=== buildZoomWebClientUrl — negative cases (canonical-only) ===');

// White-label URLs are no longer parsed — they pass through. Only canonical
// zoom.us / *.zoom.us URLs that we attempted to rewrite can throw.
expectThrows(
  'canonical zoom.us without /j/ — throws',
  () => buildZoomWebClientUrl('https://zoom.us/some-other-path'),
  'Cannot extract meeting ID',
);

expect(
  'unknown host without numeric — passthrough (not our concern)',
  buildZoomWebClientUrl('https://example.com/just-a-bare-page'),
  'https://example.com/just-a-bare-page',
);

console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
process.exit(failed > 0 ? 1 : 0);
