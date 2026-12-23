/**
 * Standalone test for buildZoomWebClientUrl — the URL parser the brick uses
 * before navigating to a Zoom meeting. Covers v0.10.5 white-label / enterprise
 * portal support (LFX, AWS Chime, Bloomberg, etc.).
 *
 * Run: npx tsx src/zoom/join.test.ts
 */

import { buildZoomWebClientUrl } from './join';
import { onZoom } from './hosts';
import { readFileSync } from 'fs';
import { join } from 'path';
import { resolvePlatform } from '../index';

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
  buildZoomWebClientUrl('https://us05web.zoom.us/j/85000000071?pwd=secret'),
  'https://app.zoom.us/wc/85000000071/join?pwd=secret',
);

expect(
  'plain zoom.us',
  buildZoomWebClientUrl('https://zoom.us/j/84000000051?pwd=abc123'),
  'https://app.zoom.us/wc/84000000051/join?pwd=abc123',
);

expect(
  'no passcode',
  buildZoomWebClientUrl('https://zoom.us/j/84000000051'),
  'https://app.zoom.us/wc/84000000051/join',
);

expect(
  'already web client URL — passthrough',
  buildZoomWebClientUrl('https://app.zoom.us/wc/85000000071/join?pwd=secret'),
  'https://app.zoom.us/wc/85000000071/join?pwd=secret',
);

expect(
  'events.zoom.us — passthrough',
  buildZoomWebClientUrl('https://events.zoom.us/ejl/AbCdEf123'),
  'https://events.zoom.us/ejl/AbCdEf123',
);

console.log('\n=== buildZoomWebClientUrl — v0.10.5 white-label passthrough ===');

// The exact URL the user reported. We deliberately do NOT rewrite it —
// the LFX portal often shows an extra page (T&C / guest-name confirm /
// captcha) before redirecting to Zoom, and a human VNC'd into the bot's
// browser needs to be able to click through it. Canonical zoom.us paths
// stay rewritten because they have no portal layer.
const LFX_URL =
  'https://zoom-lfx.platform.linuxfoundation.org/meeting/96000000084?password=example-passcode';

expect(
  'LFX zoom-portal — passthrough so user can VNC into portal page',
  buildZoomWebClientUrl(LFX_URL),
  LFX_URL,
);

expect(
  'corporate subdomain (amazon.zoom.us with /j/) — canonical wins',
  buildZoomWebClientUrl('https://amazon.zoom.us/j/85000000071?pwd=corp'),
  'https://app.zoom.us/wc/85000000071/join?pwd=corp',
);

expect(
  'white-label /m/ path — passthrough',
  buildZoomWebClientUrl('https://corp.example.com/m/85000000071?password=xyz'),
  'https://corp.example.com/m/85000000071?password=xyz',
);

expect(
  'white-label without passcode — passthrough',
  buildZoomWebClientUrl('https://portal.example.org/meeting/96000000084'),
  'https://portal.example.org/meeting/96000000084',
);

expect(
  'tricky: zoom-lfx.platform.linuxfoundation.org is NOT *.zoom.us',
  // Substring "zoom" in hostname — must NOT count as canonical
  buildZoomWebClientUrl('https://zoom-something.example.com/meeting/96000000084'),
  'https://zoom-something.example.com/meeting/96000000084',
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

console.log('\n=== buildZoomWebClientUrl — /j/, /s/ and /w/ links ===');

// A refused link is a failed case, not the end of the run.
function expectUrl(name: string, link: string, expected: string) {
  let actual: string;
  try { actual = buildZoomWebClientUrl(link); } catch (e: any) { actual = `threw: ${e.message}`; }
  expect(name, actual, expected);
}

const ID = '81234567890';
const JOIN = `https://app.zoom.us/wc/${ID}/join`;

for (const form of ['j', 's', 'w']) {
  for (const host of ['zoom.us', 'us02web.zoom.us', 'example-org.zoom.us']) {
    const link = `https://${host}/${form}/${ID}`;
    expectUrl(`${host} /${form}/ bare`, link, JOIN);
    expectUrl(`${host} /${form}/ with pwd`, `${link}?pwd=TESTPASS.1`, `${JOIN}?pwd=TESTPASS.1`);
    expectUrl(`${host} /${form}/ with tk — not forwarded`, `${link}?tk=TESTTK.1`, JOIN);
    expectUrl(
      `${host} /${form}/ with tk and pwd — only pwd kept`,
      `${link}?tk=TESTTK.1&pwd=TESTPASS.1`,
      `${JOIN}?pwd=TESTPASS.1`,
    );
  }

  const link = `https://us02web.zoom.us/${form}/${ID}`;
  expectUrl(`/${form}/ trailing slash`, `${link}/?pwd=TESTPASS`, `${JOIN}?pwd=TESTPASS`);
  expectUrl(`/${form}/ extra path parts`, `${link}/extra/123456789?pwd=TESTPASS`, `${JOIN}?pwd=TESTPASS`);
  expectUrl(`/${form}/ hash dropped`, `${link}?pwd=TESTPASS#success`, `${JOIN}?pwd=TESTPASS`);
  expectUrl(
    `/${form}/ upper-case scheme, host and path`,
    `HTTPS://US02WEB.ZOOM.US/${form.toUpperCase()}/${ID}?pwd=TestPass`,
    `${JOIN}?pwd=TestPass`,
  );
  expectUrl(`/${form}/ host token zak — never forwarded`, `${link}?zak=TESTZAK&pwd=TESTPASS`, `${JOIN}?pwd=TESTPASS`);
  expectUrl(`/${form}/ "/wc/" in a query value is not a web client link`, `${link}?zak=TEST/wc/ZAK`, JOIN);
  for (const id of ['812345678', '8123456789', '81234567890']) {
    expectUrl(`/${form}/ ${id.length}-digit id`, `https://zoom.us/${form}/${id}`, `https://app.zoom.us/wc/${id}/join`);
  }
  expectUrl(`/${form}/ pwd is URL-encoded`, `${link}?pwd=a%2Bb%26c`, `${JOIN}?pwd=a%2Bb%26c`);
}

console.log('\n=== onZoom — a page that has left Zoom ===');
for (const [url, on] of [
  ['https://app.zoom.us/wc/1/start', true], ['https://www.zoomgov.com/wc/1/start', true], ['https://eu.zoom-x.de/wc/1', true],
  ['https://zoom.com/', true], ['https://sso.example.com/?next=zoom.us', false], ['https://zoom.us.example.com/', false], ['', false],
] as const) expect(`${url || '(no address)'} → ${on ? 'still on Zoom' : 'left'}`, onZoom(url), on);

console.log('\n=== buildZoomWebClientUrl — zoomgov.com, and an LFX link with the Zoom passcode ===');

expectUrl('zoomgov /j/ — the government web client', `https://agency.zoomgov.com/j/${ID}?pwd=TESTPASS&zak=TESTZAK`,
  `https://www.zoomgov.com/wc/${ID}/join?pwd=TESTPASS`);
expectUrl('look-alike of zoomgov is not read as Zoom', `https://zoomgov.com.evil.example/j/${ID}`, `https://zoomgov.com.evil.example/j/${ID}`);
expect('LFX with the passcode — web client, the portal token dropped',
  buildZoomWebClientUrl(LFX_URL, { passcode: 'example' }), 'https://app.zoom.us/wc/96000000084/join');
expect('LFX with a blank passcode — passthrough', buildZoomWebClientUrl(LFX_URL, { passcode: ' ' }), LFX_URL);
expect('another portal with a passcode — passthrough',
  buildZoomWebClientUrl('https://portal.example.org/meeting/96000000084', { passcode: 'example' }), 'https://portal.example.org/meeting/96000000084');

console.log('\n=== buildZoomWebClientUrl — links that still fail ===');

for (const [name, link] of [
  ['8-digit id', 'https://zoom.us/s/81234567'],
  ['12-digit id — not cut down to 11', 'https://zoom.us/w/812345678901'],
  ['no id', 'https://zoom.us/s/'],
  ['id is not a number', 'https://zoom.us/w/example'],
  ['id only in the query', `https://zoom.us/s/?id=${ID}`],
  ['id only in the hash', `https://zoom.us/w/#/j/${ID}`],
  ['form deeper in the path', `https://zoom.us/rec/s/${ID}`],
  ['form is the end of a longer word', `https://zoom.us/events/${ID}`],
  ['another one-letter form', `https://zoom.us/x/${ID}`],
  ['personal link', 'https://zoom.us/my/example.room'],
  ['registration page', `https://zoom.us/meeting/register/${ID}`],
  ['user info in front of the host', `https://user:TESTPASS@zoom.us/j/${ID}`],
  ['user name in front of the host', `https://zoom.us@zoom.us/s/${ID}`],
] as const) {
  expectThrows(name, () => buildZoomWebClientUrl(link), 'Cannot extract meeting ID');
}

console.log('\n=== buildZoomWebClientUrl — Zoom X links, and hosts that only look like Zoom ===');
// Zoom X (zoom-x.de) serves the same meetings under its own domain: the id joins on app.zoom.us.
for (const host of ['zoom-x.de', 'eu02web.zoom-x.de', 'EU02WEB.ZOOM-X.DE']) {
  expectUrl(`${host} /j/ goes to the web client`, `https://${host}/j/${ID}?pwd=TESTPASS`, `${JOIN}?pwd=TESTPASS`);
}
expectThrows('zoom-x.de without a meeting id', () => buildZoomWebClientUrl('https://eu02web.zoom-x.de/j/example'), 'Cannot extract meeting ID');
expect('zoom-x.de resolves to the zoom platform', resolvePlatform(`https://eu02web.zoom-x.de/j/${ID}`), 'zoom');
for (const host of ['notzoom-x.de', 'zoom-x.de.evil.example', 'eu02web.zoom-x.evil.example']) {
  expectThrows(`${host} names no platform`, () => resolvePlatform(`https://${host}/j/${ID}`), 'Cannot infer platform');
}

// Not a Zoom host: never rewritten to the web client, handled like any other non-Zoom link.
for (const host of ['zoom.us.evil.example', 'evilzoom.us', 'evil-zoom.us', 'zoom.us@evil.example', 'evil.example/zoom.us',
  'notzoom-x.de', 'zoom-x.de.evil.example', 'zoom-x.de@evil.example', 'evil.example/zoom-x.de']) {
  for (const form of ['j', 's', 'w']) {
    const link = `https://${host}/${form}/${ID}?pwd=TESTPASS`;
    expectUrl(`look-alike ${host} /${form}/ is not read as Zoom`, link, link);
  }
}

// The debug harness takes the links the module takes: it names no Zoom domain of its own.
const harness = readFileSync(join(__dirname, '../../scripts/debug-join.ts'), 'utf8');
expect('scripts/debug-join.ts reads the one host list', String(/isZoomHost\(/.test(harness) && !/zoom(\.us|-x\.de)/.test(harness)), 'true');
console.log('\n=== a web client link copied from the address bar ===');
{
  const stale = 'fromPWA=1&ref_from=launch&_x_zm_rtaid=TEST&_x_zm_rhtaid=1&zak=TEST';
  expectUrl('session parameters are dropped, the passcode kept', `https://app.zoom.us/wc/${ID}/join?${stale}&pwd=abc.1`, `${JOIN}?pwd=abc.1`);
  expectUrl('without a passcode', `https://app.zoom.us/wc/${ID}/join?${stale}`, JOIN);
  expectUrl('on the government cloud it stays there', `https://www.zoomgov.com/wc/${ID}/join?${stale}&pwd=abc.1`, `https://www.zoomgov.com/wc/${ID}/join?pwd=abc.1`);
  expectUrl('/wc/join/<id>', `https://us05web.zoom.us/wc/join/${ID}?${stale}`, JOIN);
  expectUrl('a host start link joins as a participant', `https://app.zoom.us/wc/${ID}/start?${stale}`, JOIN);
  for (const link of [`https://portal.example.com/wc/${ID}/join?x=1`, `https://zoom.us.example.com/wc/${ID}/join?x=1`,
    'https://app.zoom.us/wc/home?x=1', `https://app.zoom.us/wc/${ID}/other?x=1`]) {
    expectUrl(`left as it is: ${link}`, link, link);
  }
}

console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
process.exit(failed > 0 ? 1 : 0);
