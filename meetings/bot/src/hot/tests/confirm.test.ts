/**
 * hot-confirm: a launch runs only the bundles meeting-api confirms as it starts; no answer runs the image's code.
 * Run: tsx src/hot/tests/confirm.test.ts
 */
import { confirmHotLaunch, confirmUrl, type ConfirmFetch } from '../confirm.js';
import { applyHotConfig, type HotBundleSpec, type HotLaunch } from '../env.js';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}

const bundle = (c: string, url: string): HotBundleSpec => ({ version: `v-${c}`, sha256: c.repeat(64), url, signature: 'c2ln', keyId: 'k', api: 1 });
const fromEnv: HotLaunch = {
  received: true, settings: {}, settingsByLanguage: {}, envByLanguage: {}, problems: [],
  join: bundle('a', 'https://s.example/b/old-join'), capture: bundle('b', 'https://s.example/b/old-capture'),
  joinPolicy: { google_meet: { maxKnocks: 3 } },
};
const CALLBACK = 'http://meeting-api:8080/bots/internal/callback/lifecycle';
const opts = { callbackUrl: CALLBACK, token: 't0k', connectionId: 'sess-1' };

function answering(body: unknown, status = 200): { fetchImpl: ConfirmFetch; asked: { url: string; init: any }[] } {
  const asked: { url: string; init: any }[] = [];
  return {
    asked,
    fetchImpl: async (url, init) => { asked.push({ url, init }); return { ok: status < 300, status, json: async () => body }; },
  };
}

check('the confirm URL sits beside the lifecycle callback',
  confirmUrl(CALLBACK) === 'http://meeting-api:8080/bots/internal/hot/launch'
  && confirmUrl('https://x.example/api/bots/internal/callback/lifecycle?a=1') === 'https://x.example/api/bots/internal/hot/launch'
  && confirmUrl('http://meeting-api:8080/other') === null && confirmUrl(undefined) === null);

{
  const fresh = { schema: 'bot-hot.v1', join: bundle('a', 'https://s.example/b/fresh-join'), capture: bundle('b', 'https://s.example/b/fresh-capture') };
  const { fetchImpl, asked } = answering({ launch: fresh, same: true });
  const c = await confirmHotLaunch(fromEnv, { ...opts, fetchImpl });
  check('the recorded run comes back with fresh links, and those are what load',
    c.status === 'same' && c.join?.url.endsWith('fresh-join') === true && c.capture?.url.endsWith('fresh-capture') === true);
  check('… asked as this session, with its token',
    asked.length === 1 && asked[0].init.headers.authorization === 'Bearer t0k'
    && JSON.parse(asked[0].init.body).connection_id === 'sess-1' && asked[0].init.redirect === 'error');
  check('… and the join policy of the environment stays', JSON.stringify(c.joinPolicy) === JSON.stringify(fromEnv.joinPolicy));
}
{
  const defaults = { schema: 'bot-hot.v1', capture: bundle('c', 'https://s.example/b/default-capture'), joinPolicy: { teams: { avModalTries: 4 } } };
  const c = await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering({ launch: defaults, same: false }).fetchImpl });
  check('a variant stopped since the spawn: the default\'s bundles and join policy, never the stopped join module',
    c.status === 'changed' && c.join === undefined && c.capture?.sha256 === 'c'.repeat(64)
    && JSON.stringify(c.joinPolicy) === '{"teams":{"avModalTries":4}}');
}
{
  const c = await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering({ launch: { schema: 'bot-hot.v1' }, same: false }).fetchImpl });
  check('an answer with no bundle runs the image\'s code', c.status === 'changed' && !c.join && !c.capture);
}
{
  // out of bounds (maxKnocks max 20), unknown field, unknown platform, a list over its total, beside good values
  const given = {
    google_meet: { maxKnocks: 99, reknockWipe: true, bogus: 1, reknockBackoffMs: [120000] },
    teams: { avModalTries: 4 }, nowhere: { x: 1 },
  };
  const answered = await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering({ launch: { schema: 'bot-hot.v1', joinPolicy: given }, same: false }).fetchImpl });
  const env = applyHotConfig({ VEXA_BOT_HOT_CONFIG: JSON.stringify({ schema: 'bot-hot.v1', joinPolicy: given }) }, () => {});
  check('an answered joinPolicy is held to the join bounds: what is out of bounds or unknown is dropped',
    answered.status === 'changed'
    && JSON.stringify(answered.joinPolicy) === '{"google_meet":{"reknockWipe":true},"teams":{"avModalTries":4}}',
    JSON.stringify(answered.joinPolicy));
  check('… exactly as the same policy from the environment is',
    JSON.stringify(answered.joinPolicy) === JSON.stringify(env.joinPolicy), `${JSON.stringify(answered.joinPolicy)} vs ${JSON.stringify(env.joinPolicy)}`);
  const strip = (ps: string[], prefix: string) => ps.filter((p) => p.startsWith(prefix)).map((p) => p.slice(prefix.length));
  check('… and the dropped fields are named, the same ones',
    (answered.problems?.length ?? 0) === 4
    && JSON.stringify(strip(answered.problems ?? [], 'confirm.joinPolicy')) === JSON.stringify(strip(env.problems, 'joinPolicy')),
    JSON.stringify([answered.problems, env.problems]));
}
{
  const bounds = () => ({ google_meet: { maxKnocks: { type: 'int' as const, default: 10, min: 1, max: 20, hot: false } } });
  const c = await confirmHotLaunch(fromEnv, { ...opts, joinBounds: bounds,
    fetchImpl: answering({ launch: { schema: 'bot-hot.v1', joinPolicy: { google_meet: { maxKnocks: 5 } } }, same: false }).fetchImpl });
  check('an answered field the bounds mark hot: false is never taken', c.status === 'changed' && c.joinPolicy === undefined
    && !!c.problems?.some((p) => p.includes('never by a launch')), JSON.stringify(c));
}
{
  const c = await confirmHotLaunch(fromEnv, { ...opts, joinBounds: () => { throw new Error('missing'); },
    fetchImpl: answering({ launch: { schema: 'bot-hot.v1', joinPolicy: { teams: { avModalTries: 4 } } }, same: false }).fetchImpl });
  check('no bounds to check an answered joinPolicy against: none of it is taken', c.status === 'changed' && c.joinPolicy === undefined && !!c.problems?.length);
}
{
  const c = await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering({ launch: { schema: 'bot-hot.v1', joinPolicy: 'knock' }, same: false }).fetchImpl });
  check('an answered joinPolicy that is not an object is dropped and named', c.status === 'changed' && c.joinPolicy === undefined && !!c.problems?.length);
}
const image = (name: string, c: Awaited<ReturnType<typeof confirmHotLaunch>>) =>
  check(name, c.status === 'unanswered' && !c.join && !c.capture && !!c.detail, JSON.stringify(c));
image('meeting-api down: the image\'s code, not the environment\'s links',
  await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: async () => { throw new Error('ECONNREFUSED'); } }));
image('a refusal: the image\'s code', await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering({}, 401).fetchImpl }));
image('a malformed answer: the image\'s code',
  await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering({ launch: { schema: 'bot-hot.v1', join: { url: 1 } }, same: true }).fetchImpl }));
image('not an answer at all: the image\'s code', await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: answering('nope').fetchImpl }));
image('no callback URL to ask: the image\'s code', await confirmHotLaunch(fromEnv, { connectionId: 'sess-1' }));
{
  const started = Date.now();
  const hang: ConfirmFetch = (_url, init) => new Promise((_, reject) => init.signal.addEventListener('abort', () => reject(new Error('timed out'))));
  const c = await confirmHotLaunch(fromEnv, { ...opts, fetchImpl: hang, timeoutMs: 50 });
  check('no answer in time: the image\'s code, within the limit', c.status === 'unanswered' && !c.join && Date.now() - started < 2_000);
}

console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
if (failed) process.exit(1);
