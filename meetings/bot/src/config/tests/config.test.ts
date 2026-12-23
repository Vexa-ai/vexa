/**
 * L1/L2 — invocation.v1 boot config (ARCHITECTURE.md §5). Drives the real ajv-backed
 * parser against the PUBLISHED goldens (P8: the goldens are the spec) and asserts:
 *   • every committed golden (minimal + full + jitsi + nextcloud_talk + telemost) parses;
 *   • the env helper round-trips VEXA_BOT_CONFIG;
 *   • off-contract input (missing required, unknown action, bad enum, non-JSON, absent)
 *     fails fast with an InvocationError (P14).
 * No browser / redis / STT. Run: npx tsx src/config/tests/config.test.ts
 */
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseInvocation, loadInvocation, InvocationError } from '../config.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const GOLDEN_DIR = join(HERE, '..', '..', '..', '..', 'shared', 'contracts', 'invocation.v1', 'golden');

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const throws = (fn: () => unknown): Error | null => { try { fn(); return null; } catch (e) { return e as Error; } };

// ── every committed invocation.v1 golden parses ──
const goldens = readdirSync(GOLDEN_DIR).filter((n) => n.startsWith('Invocation.') && n.endsWith('.json'));
check('found all invocation goldens', goldens.length === 10, `got ${goldens.join(', ')}`);
for (const g of goldens) {
  const raw = readFileSync(join(GOLDEN_DIR, g), 'utf8');
  const err = throws(() => parseInvocation(raw));
  check(`golden ${g} parses`, err === null, err?.message ?? '');
}

// ── the operator's meeting-host allowance rides typed ──
{
  const onprem = parseInvocation(readFileSync(join(GOLDEN_DIR, 'Invocation.jitsi-onprem.json'), 'utf8'));
  check('jitsi-onprem: meetingHostAllow typed', JSON.stringify(onprem.meetingHostAllow) === '["jitsi.corp.example","10.20.0.0/16"]',
    JSON.stringify(onprem.meetingHostAllow));
}

// ── typed access on the full golden ──
{
  const full = parseInvocation(readFileSync(join(GOLDEN_DIR, 'Invocation.full.json'), 'utf8'));
  check('full: platform = google_meet', full.platform === 'google_meet', full.platform);
  check('full: recordingEnabled true', full.recordingEnabled === true);
  check('full: automaticLeave threaded', full.automaticLeave?.waitingRoomTimeout === 300000, String(full.automaticLeave?.waitingRoomTimeout));
  check('full: secret token present (not logged)', typeof full.token === 'string' && full.token.length > 0);
  check('full: transcriptionModel threaded (#522)', full.transcriptionModel === 'whisper-large-v3-turbo', String(full.transcriptionModel));
  check('full: captureSignalEnabled threaded (O-TEL-1)', full.captureSignalEnabled === true, String(full.captureSignalEnabled));
}

// ── typed access on the bot-account golden (a saved bot account restores over HTTP) ──
{
  const acct = parseInvocation(readFileSync(join(GOLDEN_DIR, 'Invocation.bot-account.json'), 'utf8'));
  check('bot-account: authenticated with sessionRestoreUrl, no store fields',
    acct.authenticated === true && typeof acct.sessionRestoreUrl === 'string' && acct.userdataS3Path === undefined, String(acct.sessionRestoreUrl));
}

// ── typed access on the jitsi golden (the platform enum accepts jitsi) ──
{
  const jitsi = parseInvocation(readFileSync(join(GOLDEN_DIR, 'Invocation.jitsi.json'), 'utf8'));
  check('jitsi: platform = jitsi', jitsi.platform === 'jitsi', jitsi.platform);
  check('jitsi: meetingUrl carries the deployment host', jitsi.meetingUrl === 'https://meet.jit.si/VexaStandup', String(jitsi.meetingUrl));
}

// ── typed access on the telemost golden (the platform enum accepts telemost) ──
{
  const telemost = parseInvocation(readFileSync(join(GOLDEN_DIR, 'Invocation.telemost.json'), 'utf8'));
  check('telemost: platform = telemost', telemost.platform === 'telemost', telemost.platform);
  check('telemost: meetingUrl is the /j/<id> link', telemost.meetingUrl === 'https://telemost.yandex.ru/j/12345678901234', String(telemost.meetingUrl));
}

// ── the env helper (P7: config by env) ──
{
  const minimal = readFileSync(join(GOLDEN_DIR, 'Invocation.minimal.json'), 'utf8');
  const inv = loadInvocation({ VEXA_BOT_CONFIG: minimal } as NodeJS.ProcessEnv);
  check('loadInvocation reads VEXA_BOT_CONFIG', inv.botName === 'Vexa', inv.botName);
}

// ── fail-fast (P14) ──
{
  check('missing env → InvocationError', throws(() => loadInvocation({} as NodeJS.ProcessEnv)) instanceof InvocationError);
  check('empty string → InvocationError', throws(() => parseInvocation('   ')) instanceof InvocationError);
  check('non-JSON → InvocationError', throws(() => parseInvocation('not json {')) instanceof InvocationError);
  check('missing required field → InvocationError',
    throws(() => parseInvocation(JSON.stringify({ platform: 'google_meet', botName: 'B' }))) instanceof InvocationError);
  check('unknown property (additionalProperties:false) → InvocationError',
    throws(() => parseInvocation(JSON.stringify({ platform: 'google_meet', meetingUrl: 'x', botName: 'B', redisUrl: 'redis://r', bogus: 1 }))) instanceof InvocationError);
  check('bad platform enum → InvocationError',
    throws(() => parseInvocation(JSON.stringify({ platform: 'webex', meetingUrl: 'x', botName: 'B', redisUrl: 'redis://r' }))) instanceof InvocationError);
}

if (failed) { console.error(`\n❌ config (L1/L2): ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ config (L1/L2): the goldens parse, the env helper round-trips, and off-contract input fails fast (ajv ≡ invocation.v1).');
