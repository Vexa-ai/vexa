/**
 * Nextcloud Talk join helpers: the call-URL parser, the bot credentials, the host allow-list,
 * the one request that carries the login.
 *
 * Run: npx tsx src/nextcloudtalk/tests/join.test.ts
 */

import { parseTalkCallUrl } from '../api';
import type { Route } from 'playwright';
import { sendWithLogin, talkBotCredentials, talkHostAllowed } from '../join';

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
}
function throws(fn: () => unknown): boolean { try { fn(); return false; } catch { return true; } }

console.log('\n=== parseTalkCallUrl ===');
const a = parseTalkCallUrl('https://cloud.example.org/call/abc123xy');
check('plain call link → origin + token', a.origin === 'https://cloud.example.org' && a.token === 'abc123xy', JSON.stringify(a));
const b = parseTalkCallUrl('https://cloud.example.org/index.php/call/abc123xy/');
check('index.php form: OCS origin without it, call page with it',
  b.origin === 'https://cloud.example.org' && b.token === 'abc123xy' && b.url === 'https://cloud.example.org/index.php/call/abc123xy/', JSON.stringify(b));
const c = parseTalkCallUrl('https://example.org/nextcloud/call/Tok9');
check('sub-path install keeps its prefix in origin', c.origin === 'https://example.org/nextcloud' && c.token === 'Tok9', JSON.stringify(c));
const d = parseTalkCallUrl('https://cloud.example.org/call/abc123xy#message_12');
check('fragment dropped', d.token === 'abc123xy' && d.url === 'https://cloud.example.org/call/abc123xy');
check('http → throws (the login never travels in cleartext)', throws(() => parseTalkCallUrl('http://cloud.example.org/call/abc123xy')));
check('not a call path → throws', throws(() => parseTalkCallUrl('https://cloud.example.org/apps/spreed/')));
check('token with a path after it → throws', throws(() => parseTalkCallUrl('https://cloud.example.org/call/abc/def')));
check('garbage → throws', throws(() => parseTalkCallUrl('not a url')));

console.log('\n=== talkBotCredentials ===');
check('both set → credentials', JSON.stringify(talkBotCredentials({ NEXTCLOUD_BOT_USER: 'bot', NEXTCLOUD_BOT_PASSWORD: 'pw' })) === '{"user":"bot","password":"pw"}');
check('password missing → null', talkBotCredentials({ NEXTCLOUD_BOT_USER: 'bot' }) === null);
check('blank values → null', talkBotCredentials({ NEXTCLOUD_BOT_USER: ' ', NEXTCLOUD_BOT_PASSWORD: ' ' }) === null);

console.log('\n=== talkHostAllowed ===');
check('declared host → allowed', talkHostAllowed('https://cloud.example.org', { VEXA_NEXTCLOUD_HOSTS: 'other.example, Cloud.Example.org' }));
check('undeclared host → refused', !talkHostAllowed('https://evil.example', { VEXA_NEXTCLOUD_HOSTS: 'cloud.example.org' }));
check('no list → refused', !talkHostAllowed('https://cloud.example.org', {}));
check('undeclared port → refused', !talkHostAllowed('https://cloud.example.org:8443', { VEXA_NEXTCLOUD_HOSTS: 'cloud.example.org' }));
check('declared host:port → allowed', talkHostAllowed('https://cloud.example.org:8443', { VEXA_NEXTCLOUD_HOSTS: 'cloud.example.org:8443' }));
check('sub-path origin → host compared', talkHostAllowed('https://cloud.example.org/nc', { VEXA_NEXTCLOUD_HOSTS: 'cloud.example.org' }));

console.log('\n=== sendWithLogin ===');
function fakeRoute(status: number) {
  const seen = { fetch: null as any, aborted: false, fulfilled: false };
  const route = {
    request: () => ({ headers: () => ({ accept: 'text/html' }) }),
    fetch: async (o: any) => { seen.fetch = o; return { status: () => status }; },
    abort: async () => { seen.aborted = true; },
    fulfill: async () => { seen.fulfilled = true; },
  } as unknown as Route;
  return { route, seen };
}
(async () => {
  const r302 = fakeRoute(302);
  const sent302 = await sendWithLogin(r302.route, 'Basic x');
  check('302 → refused: aborted, not fulfilled', !sent302 && r302.seen.aborted && !r302.seen.fulfilled);
  check('the login request follows no redirect', r302.seen.fetch?.maxRedirects === 0 && r302.seen.fetch?.headers?.authorization === 'Basic x'
    && r302.seen.fetch?.headers?.accept === 'text/html', JSON.stringify(r302.seen.fetch));
  const r200 = fakeRoute(200);
  check('200 → fulfilled with that response', (await sendWithLogin(r200.route, 'Basic x')) && r200.seen.fulfilled && !r200.seen.aborted);

  console.log(`\n${passed} passed, ${failed} failed`);
  if (failed) process.exit(1);
})();
