/**
 * hot-env: a launch's settings reach the variables the lanes read; nothing else does, and nothing bad
 * stops a bot. Run: tsx src/hot/tests/env.test.ts
 */
import { execFileSync } from 'node:child_process';
import { secondEntryWaitMs } from '../../join/second-entry.js';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import Ajv2020 from 'ajv/dist/2020.js';
import { applyHotConfig, readSettingBounds, settingOk } from '../env.js';
import {
  speakerLaneConfig, withLatencyProfile, speakerStreamConfigFromEnv, DEFAULT_RECONFIRM_SEC,
  hintIsVerdictFor, languageRecheckMsFromEnv,
} from '../../config/index.js';
import { DEFAULT_MAX_ACTIVE_MS } from '../../orchestrator/active-cap.js';
import { NEVER_HEARD_WINDOW_MS, PEOPLE_STILL_HERE_WINDOW_MS } from '../../orchestrator/aloneness/index.js';

const HERE = dirname(fileURLToPath(import.meta.url));
let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}
const apply = (doc: unknown, env: NodeJS.ProcessEnv = {}) => {
  env.VEXA_BOT_HOT_CONFIG = typeof doc === 'string' ? doc : JSON.stringify(doc);
  return { env, r: applyHotConfig(env, () => {}) };
};
const table = readSettingBounds();
const all = Object.entries(table).flatMap(([g, fs]) => Object.entries(fs).map(([n, b]) => ({ g, n, b })));

{
  const env: NodeJS.ProcessEnv = { A: '1' };
  const r = applyHotConfig(env, () => {});
  check('no hot configuration: nothing received, the environment untouched', !r.received && Object.keys(env).length === 1);
}
{
  const { env, r } = apply({ schema: 'bot-hot.v1' });
  check('an empty one changes nothing', r.received && Object.keys(env).length === 1 && !r.problems.length);
}
{
  const { env, r } = apply({ schema: 'bot-hot.v1', settings: { transcription: { submitIntervalSec: 1.5, confidenceFilter: 'strict', droppedPhrases: ['thanks for watching'] }, names: { claimMinShare: 0.7 } } },
    { BOT_SPEAKER_SUBMIT_INTERVAL_SEC: '3' });
  check('settings land in the variables the lanes read, over the deployment\'s own', env.BOT_SPEAKER_SUBMIT_INTERVAL_SEC === '1.5'
    && env.BOT_STT_CONFIDENCE_FILTER === 'strict' && env.VEXA_HALLUCINATION_EXTRA === '["thanks for watching"]' && env.VEXA_CLAIM_MIN_SHARE === '0.7');
  check('… and are reported', JSON.stringify(r.settings.names) === '{"claimMinShare":0.7}' && !r.problems.length);
}
{
  const { env, r } = apply({ schema: 'bot-hot.v1', settings: {
    mixed: { turnMaxMs: 90000, dropRms: '0.01', submitTickMs: 1500.5 }, names: { claimMinShare: 0.8 },
    env: { NODE_OPTIONS: '--require x' }, transcription: { PATH: '/x', constructor: 1 }, constructor: { name: 'x' } } });
  check('out of bounds, wrong type, unknown: dropped one by one, the rest applied', env.VEXA_CLAIM_MIN_SHARE === '0.8'
    && Object.keys(env).length === 2 && r.problems.length === 7, r.problems.join(' | '));
}
for (const phrase of ['thanks\u0000you', 'thanks \ud83d', 'thanks\nyou']) {
  const { env, r } = apply({ schema: 'bot-hot.v1', settings: { transcription: { droppedPhrases: [phrase] } } });
  check('a phrase with a control character or half an emoji is dropped', r.problems.length === 1 && !env.VEXA_HALLUCINATION_EXTRA);
}
check('… and one with a whole emoji is not', settingOk(all.find((x) => x.n === 'droppedPhrases')!.b, ['thanks 🙏 all']));
for (const [why, doc] of [['not JSON', '{'], ['another schema', { schema: 'x' }], ['a list', []], ['null', 'null']] as const) {
  const { env, r } = apply(doc);
  check(`${why}: the image's values, one problem named`, r.received && r.problems.length === 1 && Object.keys(env).length === 1);
}
{
  const { r } = apply({ schema: 'bot-hot.v1', join: { version: 'x' }, capture: 'y' });
  check('a malformed bundle is named and not used', !r.join && !r.capture && r.problems.length === 2);
}

// ── the table against the code ──
check('every variable appears once', new Set(all.map((x) => x.b.env)).size === all.length);
for (const { g, n, b } of all) if (!settingOk(b, b.default)) check(`${g}.${n}: its default is inside its bounds`, false);
const src = (dir: string) => readdirSync(dir, { recursive: true, encoding: 'utf8' }).filter((f) => f.endsWith('.ts') && !f.includes('.test.')).map((f) => readFileSync(join(dir, f), 'utf8')).join('\n');
const modules = join(HERE, '..', '..', '..', 'modules');
const code = [join(HERE, '..', '..'), ...['mixed-pipeline', 'gmeet-pipeline', 'whisper'].map((m) => join(modules, m, 'src'))].map(src).join('\n');
{
  // `… X) || 4000`, `X || 4000` and `envNumber('X', 4000)` are the ways a lane reads a variable with a default
  const profile = { ...withLatencyProfile('google_meet', speakerStreamConfigFromEnv({}), {}) } as Record<string, unknown>;
  const elsewhere: Record<string, unknown> = {
    BOT_SPEAKER_MIN_AUDIO_SEC: profile.minAudioDuration, BOT_SPEAKER_SUBMIT_INTERVAL_SEC: profile.submitInterval,
    BOT_SPEAKER_CONFIRM_THRESHOLD: profile.confirmThreshold, BOT_SPEAKER_MAX_BUFFER_SEC: profile.maxBufferDuration,
    BOT_SPEAKER_IDLE_TIMEOUT_SEC: profile.idleTimeoutSec, BOT_SPEAKER_PAUSE_FINAL_MS: profile.pauseFinalMs,
    BOT_SPEAKER_MIN_FINAL_AUDIO_SEC: Number(/minFinalAudioSec \?\? ([\d.]+)/.exec(code)?.[1]),
    BOT_TRANSCRIPT_RECONFIRM_SEC: DEFAULT_RECONFIRM_SEC,
    BOT_STT_TIMEOUT_SEC: Number(/DEFAULT_STT_REQUEST_TIMEOUT_MS = ([\d_]+)/.exec(code)?.[1].replaceAll('_', '')) / 1000,
    BOT_ALONE_SILENCE_WINDOW_MS: 10 * 60 * 1000, BOT_NEVER_HEARD_WINDOW_MS: NEVER_HEARD_WINDOW_MS.default,
    BOT_PEOPLE_STILL_HERE_WINDOW_MS: PEOPLE_STILL_HERE_WINDOW_MS.default,
    BOT_MAX_ACTIVE_MS: DEFAULT_MAX_ACTIVE_MS, BOT_STT_CONFIDENCE_FILTER: 'off',
    BOT_LANGUAGE_RECHECK_SEC: languageRecheckMsFromEnv({}) / 1000, VEXA_JITSI_HINT_CUTS: hintIsVerdictFor('jitsi', {}) ? 'on' : 'off',
    VEXA_TEAMS_SECOND_ENTRY: secondEntryWaitMs({ platform: 'teams' }, {}) === undefined ? 'off' : 'on',
    VEXA_CSRC_INACTIVE_MS: Number(/CSRC_DEFAULT_INACTIVE_MS = (\d+)/.exec(code)?.[1]),
  };
  const wrong: string[] = [];
  for (const { g, n, b } of all) {
    if (b.type === 'string_list') { if (!code.includes(b.env)) wrong.push(`${g}.${n}: ${b.env} is read nowhere`); continue; }
    const m = new RegExp(`${b.env}(?:\\) \\|\\| | \\|\\| |', )(-?[\\d_.]+)`).exec(code);
    const inCode = b.env in elsewhere ? elsewhere[b.env] : m ? Number(m[1].replaceAll('_', '')) : undefined;
    if (inCode !== b.default) wrong.push(`${g}.${n}: table ${JSON.stringify(b.default)}, code ${JSON.stringify(inCode)}`);
  }
  check(`the table's defaults are what the image's code uses (${all.length} settings)`, wrong.length === 0, wrong.join(' | '));
}
{
  const first = /^import .*$/m.exec(readFileSync(join(HERE, '../../index.ts'), 'utf8'))?.[0] ?? '';
  check('hot-env is the first import of the composition root', first.includes("'./hot/env.js'"), first);
  const outside: string[] = [];
  const read = new Set<string>();
  const follow = (file: string): void => {
    if (read.has(file)) return;
    read.add(file);
    for (const [, from] of readFileSync(join(HERE, '..', file), 'utf8').matchAll(/^import .* from .(.*).;$/gm)) {
      if (/^\.\/[\w-]+\.js$/.test(from)) follow(from.slice(2).replace(/js$/, 'ts'));
      else if (!from.startsWith('node:')) outside.push(`${file}: ${from}`);
    }
  };
  follow('env.ts');
  check('… and, with the files of its folder it reads, imports Node builtins only', outside.length === 0 && read.size > 1, outside.join());
}
{
  // end to end: the process starts with the document, the lane's module loads with the value
  const probe = "import './src/hot/env.ts'; const c = await import('./src/transcription/bot-pipeline.ts'); console.log('GAP=' + c.PER_TRACK_ONSET_GAP_MS);";
  const run = (doc?: unknown) => /GAP=(\d+)/.exec(execFileSync(process.execPath, ['--import', 'tsx', '--input-type=module', '-e', probe], {
    cwd: join(HERE, '../../..'), encoding: 'utf8', env: { ...process.env, ...(doc ? { VEXA_BOT_HOT_CONFIG: JSON.stringify(doc) } : {}) } }))?.[1];
  check('a real process runs the image\'s value without one, the hot value with it',
    run() === '2000' && run({ schema: 'bot-hot.v1', settings: { transcription: { perTrackOnsetGapMs: 1234 } } }) === '1234');
}
{
  // Teams has its own window and its own settings: today's values without a document, the hot ones with it
  const probe = "import './src/hot/env.ts'; const { createBotPipeline } = await import('./src/transcription/bot-pipeline.ts');"
    + "createBotPipeline({ platform: 'teams', botName: 'b' }, {}, { transcribe: async () => ({}), createTeamsTranscriber: (o) => { console.log('TUNING=' + JSON.stringify([o.buffer, o.persistTimeoutMs, o.onsetGapMs])); return {}; } });";
  const run = (doc?: unknown) => JSON.parse(/TUNING=(.*)/.exec(execFileSync(process.execPath, ['--import', 'tsx', '--input-type=module', '-e', probe], {
    cwd: join(HERE, '../../..'), encoding: 'utf8', env: { ...process.env, ...(doc ? { VEXA_BOT_HOT_CONFIG: JSON.stringify(doc) } : {}) } }))![1]);
  const buffer = readFileSync(join(modules, 'buffer', 'src', 'gmeet-compatible-buffer.ts'), 'utf8');
  const lane = readFileSync(join(modules, 'mixed-pipeline', 'src', 'teams-csrc', 'pipeline.ts'), 'utf8');
  const own = (text: string, name: string) => Number(new RegExp(`\\b${name} \\?\\? (\\d+)`).exec(text)?.[1]);
  const [b, persist, gap] = run();
  check('the Teams lane runs its own built-in values without a document',
    Object.entries(b).every(([k, v]) => own(buffer, k) === v) && Object.keys(b).length === 5
    && own(lane, 'persistTimeoutMs') === persist && own(lane, 'onsetGapMs') === gap, JSON.stringify([b, persist, gap]));
  const [hot] = run({ schema: 'bot-hot.v1', settings: { teams: { minAudioSec: 0.75, confirmThreshold: 1 }, transcription: { submitIntervalSec: 5 } } });
  check('a hot Teams setting reaches the Teams lane, and a Meet/Zoom one does not',
    hot.minAudioDuration === 0.75 && hot.confirmThreshold === 1 && hot.submitInterval === 2, JSON.stringify(hot));
  const [perLang] = run({ schema: 'bot-hot.v1', settings: { teams: { minAudioSec: 1 } },
    settingsByLanguage: { en: { teams: { submitIntervalSec: 1 }, transcription: { confirmThreshold: 2 } } } });
  check('a Teams value for English goes to the Teams window as English\'s own, beside everyone\'s',
    perLang.minAudioDuration === 1 && perLang.submitInterval === 2 && JSON.stringify(perLang.byLanguage) === '{"en":{"submitInterval":1}}', JSON.stringify(perLang));
}
{
  const env: NodeJS.ProcessEnv = { VEXA_BOT_HOT_CONFIG: JSON.stringify({ schema: 'bot-hot.v1', settingsByLanguage: {
    en: { transcription: { submitIntervalSec: 0.5, reconfirmSec: 5 }, teams: { minAudioSec: 99 } }, English: { teams: { minAudioSec: 1 } }, ru: {} } }) };
  const got = applyHotConfig(env, () => {});
  check('one language\'s values: only per-language settings, in bounds, under a language code, and none in the environment',
    JSON.stringify(got.settingsByLanguage) === '{"en":{"transcription":{"submitIntervalSec":0.5}}}' && got.problems.length === 3
    && Object.keys(env).length === 1, JSON.stringify([got, env]));
  const lane = speakerLaneConfig('google_meet', {}, got.envByLanguage);
  check('the Meet lane keeps its tuning and gets English\'s own beside it',
    lane?.submitInterval === 1 && JSON.stringify(lane?.byLanguage) === '{"en":{"submitInterval":0.5}}'
    && speakerLaneConfig('google_meet', {})?.byLanguage === undefined, JSON.stringify(lane));
}
{
  const env: NodeJS.ProcessEnv = { BOT_ALONE_SILENCE_WINDOW_MS: '900000', BOT_PEOPLE_STILL_HERE_WINDOW_MS: '0' };
  const { r } = apply({ schema: 'bot-hot.v1', settings: { capture: {
    aloneSilenceWindowMs: 600000, peopleStillHereWindowMs: 600000, csrcDeathMs: 30000,
  } } }, env);
  check('a value the table keeps for the deployment is never taken from a launch, in bounds or not',
    env.BOT_ALONE_SILENCE_WINDOW_MS === '900000' && env.BOT_PEOPLE_STILL_HERE_WINDOW_MS === '0' && env.VEXA_CSRC_DEATH_MS === '30000'
    && r.problems.some((p) => p.includes('aloneSilenceWindowMs')) && r.settings.capture?.aloneSilenceWindowMs === undefined
    && r.problems.some((p) => p.includes('peopleStillHereWindowMs')) && r.settings.capture?.peopleStillHereWindowMs === undefined, r.problems.join());
  check('the table marks them so', table.capture.aloneSilenceWindowMs.hot === false && table.capture.peopleStillHereWindowMs.hot === false);
}
{
  const dir = join(HERE, '..', '..', '..', '..', 'shared', 'contracts', 'bot-hot.v1');
  const schema = JSON.parse(readFileSync(join(dir, 'bot-hot.schema.json'), 'utf8'));
  const ajv = new (Ajv2020 as any)({ strict: false }); ajv.addSchema(schema);
  const { r } = apply(readFileSync(join(dir, 'golden', 'Launch.full.json'), 'utf8'));
  check('the contract\'s golden launch is read whole', !!r.join && !!r.capture && !!r.joinPolicy && !r.problems.length, r.problems.join());
  check('the report conforms to the contract', ajv.validate({ $ref: `${schema.$id}#/$defs/Report` }, { settings: r.settings, problems: r.problems }) as boolean);
}

{
  const { r } = apply({ schema: 'bot-hot.v1', joinPolicy: { google_meet: { maxKnocks: 0, selectorPollMs: 300 }, zoom: { admissionCheckTries: 11 } } });
  check('a joinPolicy from the environment is held to the join bounds: out of bounds is dropped and named',
    JSON.stringify(r.joinPolicy) === '{"google_meet":{"selectorPollMs":300}}'
    && r.problems.some((p) => p.startsWith('joinPolicy.google_meet.maxKnocks=0'))
    && r.problems.some((p) => p.startsWith('joinPolicy.zoom.admissionCheckTries=11')), JSON.stringify([r.joinPolicy, r.problems]));
}
{
  // 6 knocks: waits 100000 + 4 x 120000 fit total_max (600000); 7 knocks: 100000 + 5 x 120000 do not
  const ok = apply({ schema: 'bot-hot.v1', joinPolicy: { google_meet: { reknockBackoffMs: [100000, 120000], maxKnocks: 6 } } }).r;
  const over = apply({ schema: 'bot-hot.v1', joinPolicy: { google_meet: { reknockBackoffMs: [100000, 120000], maxKnocks: 7 } } }).r;
  check('a knock wait list is checked against the knock count it runs with',
    JSON.stringify(ok.joinPolicy?.google_meet?.reknockBackoffMs) === '[100000,120000]'
    && over.joinPolicy?.google_meet?.reknockBackoffMs === undefined && over.joinPolicy?.google_meet?.maxKnocks === 7);
}
{
  const zoom = (values: object) => apply({ schema: 'bot-hot.v1', joinPolicy: { zoom: values } }).r;
  const bad = zoom({ hostNotStartedRetryMs: 60000, hostNotStartedMaxWaitMs: 60000, admissionCheckTries: 5 });
  check('a retry interval that is not under its longest wait is dropped together with it, and named',
    JSON.stringify(bad.joinPolicy) === '{"zoom":{"admissionCheckTries":5}}' && bad.problems.length === 1, JSON.stringify([bad.joinPolicy, bad.problems]));
  check('... also when the wait is the usual one, or the only other value', zoom({ hostNotStartedRetryMs: 60000 }).joinPolicy?.zoom?.hostNotStartedRetryMs === 60000
    && zoom({ hostNotStartedRetryMs: 60000, hostNotStartedMaxWaitMs: 1000 }).joinPolicy === undefined);
  check('... and a longest wait given alone is kept', zoom({ hostNotStartedMaxWaitMs: 0 }).joinPolicy?.zoom?.hostNotStartedMaxWaitMs === 0);
}
console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
if (failed) process.exit(1);
