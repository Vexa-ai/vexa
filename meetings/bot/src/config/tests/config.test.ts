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
import { parseInvocation, loadInvocation, InvocationError, speakerStreamConfigFromEnv, sttTimeoutMsFromEnv, withLatencyProfile, reconfirmSecFromEnv, sttBiasFromEnv } from '../config.js';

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

// ── speaker-stream env tuning ─────────────────────────────────────────────────
{
  const warnings: string[] = [];
  const config = speakerStreamConfigFromEnv({
    BOT_SPEAKER_MIN_AUDIO_SEC: '1',
    BOT_SPEAKER_SUBMIT_INTERVAL_SEC: '1.5',
    BOT_SPEAKER_CONFIRM_THRESHOLD: '1',
    BOT_SPEAKER_MAX_BUFFER_SEC: '30',
    BOT_SPEAKER_IDLE_TIMEOUT_SEC: '15',
  }, (message) => warnings.push(message));
  check('speaker-stream env values reach the config', config?.minAudioDuration === 1 && config.submitInterval === 1.5 && config.confirmThreshold === 1 && config.maxBufferDuration === 30 && config.idleTimeoutSec === 15);
  check('valid speaker-stream env emits no warnings', warnings.length === 0, warnings.join('; '));

  const invalidWarnings: string[] = [];
  const invalid = speakerStreamConfigFromEnv({
    BOT_SPEAKER_MIN_AUDIO_SEC: 'nope',
    BOT_SPEAKER_CONFIRM_THRESHOLD: '1.5',
  }, (message) => invalidWarnings.push(message));
  check('invalid speaker-stream values fall back loudly', invalid === undefined && invalidWarnings.length === 2, invalidWarnings.join('; '));

  const minFinal = speakerStreamConfigFromEnv({ BOT_SPEAKER_MIN_FINAL_AUDIO_SEC: '0.6' }, () => {});
  check('BOT_SPEAKER_MIN_FINAL_AUDIO_SEC reaches the config', minFinal?.minFinalAudioSec === 0.6, JSON.stringify(minFinal));
}

// ── STT request timeout from env (BOT_STT_TIMEOUT_SEC) ─────────────────────────
{
  const warnings: string[] = [];
  check('BOT_STT_TIMEOUT_SEC unset → client default', sttTimeoutMsFromEnv({}, (m) => warnings.push(m)) === undefined);
  check('BOT_STT_TIMEOUT_SEC=45 → 45000 ms', sttTimeoutMsFromEnv({ BOT_STT_TIMEOUT_SEC: '45' }) === 45_000);
  check('BOT_STT_TIMEOUT_SEC under 20 s is refused loudly (default kept)',
    sttTimeoutMsFromEnv({ BOT_STT_TIMEOUT_SEC: '5' }, (m) => warnings.push(m)) === undefined && warnings.length === 1, warnings.join('; '));
}

{
  const dflt = withLatencyProfile('google_meet', undefined, {});
  check('default (unset): ONE pipeline — fast drafts (pause finals, pipelined drafts) because reconfirmation is on',
    dflt?.pauseFinalMs === 500 && dflt?.confirmThreshold === 1 && dflt?.pipelineDrafts === true, JSON.stringify(dflt));
  check('BOT_TRANSCRIPTION_LATENCY=standard → config unchanged', withLatencyProfile('google_meet', undefined, { BOT_TRANSCRIPTION_LATENCY: 'standard' }) === undefined);
  check('reconfirmation off (BOT_TRANSCRIPT_RECONFIRM_SEC=0) → the confirm-on-agreement lane, never first versions as final',
    withLatencyProfile('google_meet', undefined, { BOT_TRANSCRIPT_RECONFIRM_SEC: '0' }) === undefined);
  check('reconfirm seconds: unset 10, 0 off, junk falls back to 10, capped at 30',
    reconfirmSecFromEnv({}) === 10 && reconfirmSecFromEnv({ BOT_TRANSCRIPT_RECONFIRM_SEC: '0' }) === 0
      && reconfirmSecFromEnv({ BOT_TRANSCRIPT_RECONFIRM_SEC: 'x' }) === 10 && reconfirmSecFromEnv({ BOT_TRANSCRIPT_RECONFIRM_SEC: '99' }) === 30);
  const meet = withLatencyProfile('google_meet', { maxBufferDuration: 12 }, { BOT_TRANSCRIPTION_LATENCY: 'low' });
  check('low on a per-participant track: pause finals, single-answer confirm, pipelined drafts; explicit knobs win',
    meet?.pauseFinalMs === 500 && meet?.confirmThreshold === 1 && meet?.pipelineDrafts === true && meet?.maxBufferDuration === 12, JSON.stringify(meet));
  const note = withLatencyProfile('voice_note', undefined, { BOT_TRANSCRIPTION_LATENCY: 'low' });
  check('low on a voice note: pause finals without pipelined drafts', note?.pauseFinalMs === 700 && !note?.pipelineDrafts, JSON.stringify(note));
}

// ── STT bias knobs: nothing is sent when unset ──
{
  check('BOT_STT_HOTWORDS / BOT_STT_PROMPT: passed when set, absent when unset or blank',
    JSON.stringify(sttBiasFromEnv({ BOT_STT_HOTWORDS: ' Robin, review queue ', BOT_STT_PROMPT: 'A meeting about the project.' }))
      === JSON.stringify({ hotwords: 'Robin, review queue', initialPrompt: 'A meeting about the project.' })
      && JSON.stringify(sttBiasFromEnv({ BOT_STT_HOTWORDS: '  ' })) === '{}' && JSON.stringify(sttBiasFromEnv({})) === '{}');
  check("a person's own endpoint never gets the deployment's words",
    JSON.stringify(sttBiasFromEnv({ BOT_STT_HOTWORDS: 'Robin', BOT_STT_PROMPT: 'A meeting.' }, 'customer')) === '{}');
}

if (failed) { console.error(`\n❌ config env tuning: ${failed} check(s) FAILED.`); process.exit(1); }
