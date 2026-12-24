/**
 * The speech and capture settings of the table: what each one is without a rollout, that a launch's value reaches
 * the code that uses it, and what a wrong one leaves in place. Run: tsx src/hot/tests/speech-settings.test.ts
 *
 * The values are read in a process of their own that starts as the bot does: hot/env.ts first, the lanes after it.
 */
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { hintIsVerdictFor, orderedPairFromEnv, sttBackPressureFromEnv, sttRequestTimingFromEnv } from '../../config/index.js';
import { silenceLevels } from '../../../modules/whisper/src/answer.js';
import { readSettingBounds, settingOk } from '../env.js';

const BOT = join(dirname(fileURLToPath(import.meta.url)), '../../..');
let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}
const table = readSettingBounds();

/** The number each setting was, written in the code, before it became one. */
const BEFORE: Record<string, Record<string, number | string>> = {
  transcription: {
    sttMinTimeoutMs: 30_000, sttTimeoutPerAudioSec: 3, sttMinUploadBytesPerSec: 16_384, languageRecheckSec: 0,
    quietVoiceRms: 0.0025, quietVoiceSec: 0.25, repeatLoopMin: 3, reconfirmLostWords: 4,
    sttBreakerThreshold: 3, sttOverloadPauseBaseMs: 2000, sttOverloadPauseMaxMs: 30_000,
  },
  teams: { sttRetryBaseMs: 5000, sttRetryMaxMs: 60_000 },
  mixed: {
    sttRetryBaseMs: 30_000, sttRetryMax: 3, jitsiHintCuts: 'on', hintCutLagMs: 1000, hintCutMinTurnMs: 300, missedOpenMs: 12_000,
    firstTurnReachMs: 12_000, promptTailChars: 200, silencePromptResetMs: 3000, minNewAudioMs: 500, repeatReachMs: 4000,
    tailDedupChars: 120, minLanguageProbability: 0.3,
  },
  names: { fragmentMaxMs: 1500 },
  capture: { csrcInactiveMs: 800 },
};
const rows = Object.entries(BEFORE).flatMap(([g, own]) => Object.entries(own).map(([n, was]) => ({ g, n, was, b: table[g][n] })));
for (const { g, n, was, b } of rows) check(`${g}.${n} is ${was} without a rollout`, b?.default === was, JSON.stringify(b?.default));

/** What the lanes run with, in a process started like the bot. */
const PROBE = `
import './src/hot/env.ts';
const timeouts = [], real = globalThis.setTimeout;
globalThis.setTimeout = (f, ms, ...a) => { if (ms >= 15000) timeouts.push(ms); return real(f, ms, ...a); };
globalThis.fetch = async () => new Response(JSON.stringify({ text: '', segments: [] }), { headers: { 'content-type': 'application/json' } });
const { createTranscribe } = await import('./src/transcription/stt.ts');
const { createBotPipeline } = await import('./src/transcription/bot-pipeline.ts');
const { languageRecheckMsFromEnv } = await import('./src/config/index.ts');
const { SttGate } = await import('@vexa/transcribe-whisper');
let gate;
for (const name of ['acquire']) { const own = SttGate.prototype[name]; SttGate.prototype[name] = function () { gate = [this.threshold, this.baseMs, this.maxMs]; return own.call(this); }; }
const { CSRC_RESOLVED_INACTIVE_MS } = await import('./src/capture/transport-edges.ts');
const { readLaneSettings } = await import('./modules/mixed-pipeline/src/transcriber/settings.ts');
const { hallucinationRule } = await import('./modules/mixed-pipeline/src/transcriber/hallucination-gate.ts');
const { isHallucination } = await import('./modules/gmeet-pipeline/src/hallucinations/filter.ts');
const { dropSilentSegments } = await import('./modules/whisper/src/answer.ts');
const { createGmeetPipeline } = await import('./modules/gmeet-pipeline/src/index.ts');
let seed = 7;
const noise = Float32Array.from({ length: 160000 }, () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 1073741824 - 1; });
await createTranscribe({ platform: 'teams', transcriptionServiceUrl: 'http://127.0.0.1:9' })(noise);
let mixed, teams;
const inv = (platform) => ({ platform, botName: 'b' });
const transcribe = async () => ({ text: '', segments: [] });
await createBotPipeline(inv('jitsi'), {}, { transcribe, createMixedTranscriber: async (cb) => { mixed = cb; return {}; } }).start();
createBotPipeline(inv('teams'), {}, { transcribe, createTeamsTranscriber: (o) => { teams = o; return {}; } });
let phase = 0;
const voice = (level) => (_, i) => {
  const t = i / 16000, syllable = Math.max(0, Math.sin(8 * Math.PI * t));
  phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(1.4 * Math.PI * t))) / 16000;
  return level * 2 * syllable * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
};
const quiet = Float32Array.from({ length: 32000 }, voice(0.003));
const segment = { start: 0, end: 2, text: 'a quiet word', avg_logprob: -0.2 };
const kept = dropSilentSegments({ text: segment.text, segments: [segment] }, quiet, 16000, true).segments.length;
let sent = 0;
const meet = createGmeetPipeline({ transcribe: async () => { sent++; return { text: '', segments: [] }; }, coverageLogIntervalMs: 0,
  sink: { segment() {}, draft() {}, finalize() {} }, config: { quietVoice: true } });
phase = 0;
const turn = Float32Array.from({ length: 32768 }, voice(0.006));
for (let n = 0; n < 8; n++) meet.feedAudio(0, 'Anna', turn.subarray(n * 4096, (n + 1) * 4096), 1800000000000 + n * 256);
await meet.dispose();
const looped = 'i love it i love it i love it';
console.log('GOT=' + JSON.stringify({
  timeout: timeouts[0], recheckMs: languageRecheckMsFromEnv(), csrcInactiveMs: CSRC_RESOLVED_INACTIVE_MS,
  loop: [hallucinationRule(looped), isHallucination(looped)], quietKept: kept, quietSent: sent > 0,
  mixed: [mixed.hintIsVerdict, mixed.sttRetryBaseMs, mixed.sttRetryMax], teams: [teams.sttRetryBaseMs, teams.sttRetryMaxMs],
  lane: readLaneSettings(), gate,
}));
process.exit(0);
`;
function start(settings?: unknown): any {
  const env: NodeJS.ProcessEnv = { ...process.env };
  for (const fields of Object.values(table)) for (const b of Object.values(fields)) delete env[b.env];
  delete env.VEXA_BOT_HOT_CONFIG;
  if (settings) env.VEXA_BOT_HOT_CONFIG = JSON.stringify({ schema: 'bot-hot.v1', settings });
  const out = execFileSync(process.execPath, ['--import', 'tsx', '--input-type=module', '-e', PROBE], { cwd: BOT, encoding: 'utf8', env, stdio: ['ignore', 'pipe', 'pipe'] });
  return JSON.parse(/GOT=(.*)/.exec(out)![1]);
}
/** The names the mixed lane gives the settings it reads itself. */
const LANE = ['hintCutLagMs', 'hintCutMinTurnMs', 'missedOpenMs', 'firstTurnReachMs', 'promptTailChars', 'silencePromptResetMs',
  'minNewAudioMs', 'repeatReachMs', 'tailDedupChars', 'minLanguageProbability'];

const image = start();
{
  check('without a rollout the lanes run the numbers from before',
    JSON.stringify([image.recheckMs, image.csrcInactiveMs, image.mixed, image.teams, image.loop, image.quietKept, image.quietSent])
      === JSON.stringify([0, 800, [true, 30_000, 3], [5000, 60_000], ['repetition', true], 1, true])
    && LANE.every((n) => image.lane[n] === BEFORE.mixed[n]) && image.lane.fragmentMaxMs === 1500, JSON.stringify(image));
  check('… and the pauses for an overloaded service', JSON.stringify(image.gate) === '[3,2000,30000]', JSON.stringify(image.gate));
  // 10 s of audio: 30 s, and the time its upload takes at 16 KiB/s
  check('… and a request\'s timeout is 3 s a second of audio and its upload', image.timeout > 30_000 && image.timeout < 60_000, String(image.timeout));
}
{
  // every number at its upper bound, but where that would be the value of before
  const mixed = Object.fromEntries(LANE.map((n) => [n, table.mixed[n].max]));
  const got = start({
    transcription: { sttTimeoutPerAudioSec: 5, languageRecheckSec: 60, quietVoiceRms: 0.0039, quietVoiceSec: 2, repeatLoopMin: 4 },
    teams: { sttRetryBaseMs: 1000, sttRetryMaxMs: 7000 }, names: { fragmentMaxMs: 900 }, capture: { csrcInactiveMs: 1200 },
    mixed: { ...mixed, sttRetryBaseMs: 2000, sttRetryMax: 5, jitsiHintCuts: 'off' },
  });
  check('transcription: a launch\'s values reach the request, the filters and the language test',
    got.timeout === image.timeout + 20_000 && got.recheckMs === 60_000 && got.quietKept === 0 && got.quietSent === false
    && JSON.stringify(got.loop) === '[null,false]', JSON.stringify(got));
  check('teams: … reach the retry of a refused window', JSON.stringify(got.teams) === '[1000,7000]', JSON.stringify(got.teams));
  check('mixed: … reach the lane; jitsiHintCuts off takes the hint for a tile',
    JSON.stringify(got.mixed) === '[false,2000,5]' && LANE.every((n) => got.lane[n] === table.mixed[n].max), JSON.stringify([got.mixed, got.lane]));
  check('names: … reach the lane', got.lane.fragmentMaxMs === 900);
  check('capture: … reach what the page is started with', got.csrcInactiveMs === 1200);
}
{
  const fast = start({ transcription: { sttMinTimeoutMs: 80_000 } }), upload = start({ transcription: { sttMinUploadBytesPerSec: 32_768 } });
  check('the least timeout and the slowest upload reach the request',
    fast.timeout === 80_000 && Math.abs(upload.timeout - 30_000 - (image.timeout - 30_000) / 2) <= 1, JSON.stringify([image.timeout, fast.timeout, upload.timeout]));
}
{
  const bad: Record<string, Record<string, unknown>> = {};
  for (const { g, n, b } of rows) (bad[g] ??= {})[n] = b.type === 'enum' ? 'maybe' : b.max! + 1;
  check('above its bounds each one is refused', rows.every(({ g, n, b }) => !settingOk(b, bad[g][n])));
  check('… and the lanes run as without a rollout', JSON.stringify(start(bad)) === JSON.stringify(image));
  for (const { g, n, b } of rows) bad[g][n] = b.type === 'enum' ? true : String(b.default);
  check('a value of the wrong type changes nothing either', JSON.stringify(start(bad)) === JSON.stringify(image));
  check('below its bounds each number is refused', rows.every(({ b }) => b.type === 'enum' || !settingOk(b, b.min! - 1)));
}

// ── two values that keep an order ──
{
  const quiet = () => {};
  const pair = (env: NodeJS.ProcessEnv) => orderedPairFromEnv(env, ['LOW', 5000], ['HIGH', 60_000], quiet).join();
  check('retry waits: in order they stand; the first above the longest gives both built-in values',
    pair({ LOW: '6000', HIGH: '6000' }) === '6000,6000' && pair({ LOW: '6001', HIGH: '6000' }) === '5000,60000'
    && pair({ LOW: 'x', HIGH: '' }) === '5000,60000');
  check('… also when only the longest is set, under the first\'s built-in value', pair({ HIGH: '4000' }) === '5000,60000');
  check('… and from a launch', JSON.stringify(start({ teams: { sttRetryBaseMs: 50_000, sttRetryMaxMs: 40_000 } }).teams) === '[5000,60000]');
}
{
  const timing = (env: NodeJS.ProcessEnv) => { const t = sttRequestTimingFromEnv(env, () => {}); return `${t.minRequestTimeoutMs},${t.requestTimeoutMs}`; };
  check('request timeout: a least one above the longest gives both built-in values',
    timing({ BOT_STT_MIN_TIMEOUT_MS: '50000', BOT_STT_TIMEOUT_SEC: '40' }) === '30000,undefined'
    && timing({ BOT_STT_MIN_TIMEOUT_MS: '91000' }) === '30000,undefined' && timing({ BOT_STT_MIN_TIMEOUT_MS: '40000', BOT_STT_TIMEOUT_SEC: '40' }) === '40000,40000');
  check('… a longest one set alone stays, as before', timing({ BOT_STT_TIMEOUT_SEC: '20' }) === '30000,20000');
  check('… and from a launch', start({ transcription: { sttMinTimeoutMs: 100_000, sttTimeoutSec: 40 } }).timeout === image.timeout);
}
{
  const got = start({ transcription: { sttBreakerThreshold: 5, sttOverloadPauseBaseMs: 500, sttOverloadPauseMaxMs: 9000 } });
  check('overload pauses: a launch\'s values reach the gate', JSON.stringify(got.gate) === '[5,500,9000]', JSON.stringify(got.gate));
  const wrong = sttBackPressureFromEnv({ BOT_STT_OVERLOAD_PAUSE_BASE_MS: '9000', BOT_STT_OVERLOAD_PAUSE_MAX_MS: '5000' }, () => {});
  check('… a first pause above the longest gives both built-in values', wrong.overloadBackoffBaseMs === 2000 && wrong.overloadBackoffMaxMs === 30_000);
}
{
  const levels = (env: NodeJS.ProcessEnv) => Object.values(silenceLevels(env)).join();
  check('quiet voice: a level above the silence level gives both built-in values',
    levels({ VEXA_QUIET_VOICE_RMS: '0.006', VEXA_SILENT_SEGMENT_RMS: '0.005' }) === '0.004,0.0025'
    && levels({ VEXA_QUIET_VOICE_RMS: '0.005', VEXA_SILENT_SEGMENT_RMS: '0.005' }) === '0.005,0.005');
  check('… a silence level set alone stays, as before', levels({ VEXA_SILENT_SEGMENT_RMS: '0.001' }) === '0.001,0.0025');
  check('… and from a launch', start({ transcription: { quietVoiceRms: 0.02 } }).quietKept === 1);
}
check('the switch is for Jitsi only', hintIsVerdictFor('jitsi', {}) && !hintIsVerdictFor('jitsi', { VEXA_JITSI_HINT_CUTS: 'off' }) && !hintIsVerdictFor('teams', {}));

// ── the signing tool ──
{
  const dir = mkdtempSync(join(tmpdir(), 'speech-settings-'));
  const tool = (...args: string[]) => execFileSync(process.execPath, ['--import', 'tsx', join(BOT, 'scripts', 'bot-hot.ts'), ...args], { cwd: BOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
  const key = JSON.parse(tool('keygen', '--id', 'test', '--out', join(dir, 'keys'))).private_key_file;
  const sign = (settings: unknown) => tool('rollout', '--default', '--settings', JSON.stringify(settings), '--store', join(dir, 'store'), '--key', key, '--key-id', 'test');
  const all = (pick: (b: (typeof rows)[number]['b']) => unknown) => rows.reduce<Record<string, Record<string, unknown>>>((doc, { g, n, b }) => { (doc[g] ??= {})[n] = pick(b); return doc; }, {});
  for (const [what, doc] of [['lower', all((b) => b.min ?? 'off')], ['upper', all((b) => b.max ?? 'on')]] as const) {
    sign(doc);
    const stored = JSON.parse(JSON.parse(readFileSync(join(dir, 'store', 'rollout.json'), 'utf8')).payload);
    check(`bot-hot signs every one at its ${what} bound`, JSON.stringify(stored.default.settings) === JSON.stringify(doc));
  }
  let refused = '';
  try { sign({ mixed: { promptTailChars: 0 } }); } catch (e: any) { refused = String(e.stderr); }
  check('… and refuses one outside them', refused.startsWith('bot-hot:'), refused);
  rmSync(dir, { recursive: true });
}
console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
if (failed) process.exit(1);
