/**
 * scripts/bot-hot.ts end to end on a folder store: what it publishes is what the bot accepts, and it
 * refuses a rollout meeting-api or a bot would not run. Run: tsx src/hot/tests/bot-hot-cli.test.ts
 */
import { execFileSync } from 'node:child_process';
import { createPublicKey, verify } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import Ajv2020 from 'ajv/dist/2020.js';
import { loadJoinModule } from '../../join/loader.js';
import { loadCaptureScript } from '../../capture/capture-loader.js';

const BOT = join(dirname(fileURLToPath(import.meta.url)), '../../..');
let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}
const dir = mkdtempSync(join(tmpdir(), 'bot-hot-cli-'));
const store = join(dir, 'store');
const run = (...args: string[]) => JSON.parse(execFileSync(process.execPath, ['--import', 'tsx', join(BOT, 'scripts', 'bot-hot.ts'), ...args], { cwd: BOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }));
const refused = (...args: string[]): string => { try { run(...args); return ''; } catch (e: any) { return String(e.stderr); } };

(async () => {
  const k = run('keygen', '--id', 'test', '--out', join(dir, 'keys'));
  const keys = [k.trusted_key_entry];
  const signed = ['--store', store, '--key', k.private_key_file, '--key-id', 'test'];
  const read = () => {
    const env = JSON.parse(readFileSync(join(store, 'rollout.json'), 'utf8'));
    return { env, doc: JSON.parse(env.payload) };
  };
  const spec = (version: string) => {
    const a = read().doc.artifacts[version];
    return { version, sha256: a.sha256, url: `https://s.example/${a.key}`, signature: a.signature, keyId: a.key_id, api: a.api };
  };
  const opts = { keys, bundleUrls: ['https://s.example/bundles/'], log: () => {},
    fetchImpl: (async (u: string) => { const b = readFileSync(join(store, new URL(u).pathname)); return new Response(new Uint8Array(b)); }) as unknown as typeof fetch };

  run('publish', 'join', '--version', 'join-1', ...signed);
  const j = await loadJoinModule(spec('join-1'), opts);
  check('a published join bundle is the one the bot runs', j.report.source === 'bundle' && j.join.JOIN_BUNDLE_VERSION === 'join-1', JSON.stringify(j.report));

  const imagePath = join(BOT, 'dist', 'browser-utils.global.js');
  if (existsSync(imagePath)) {
    run('publish', 'capture', '--version', 'capture-1', ...signed);
    const c = await loadCaptureScript(spec('capture-1'), { ...opts, imagePath });
    check('a published capture script is the image\'s own, byte for byte', c.report.source === 'bundle' && 'content' in c.script && c.script.content === readFileSync(imagePath, 'utf8'), JSON.stringify(c.report));
  } else console.log('  (dist/browser-utils.global.js is not built: the capture bundle is not checked here)');

  run('rollout', '--add-test-room', 'google_meet:abc-defg-hij', ...signed);
  run('rollout', '--variant', 'v1', '--join', 'join-1', '--test-rooms', '--percent', '100', '--settings', '{"names":{"claimMinShare":0.7}}', ...signed);
  const { env, doc } = read();
  check('the stored rollout verifies', verify(null, Buffer.from(`bot-hot-rollout.v1\n${env.payload}`), createPublicKey(k.trusted_key_entry.ed25519_public_pem), Buffer.from(env.signature, 'base64')));
  const schema = JSON.parse(readFileSync(join(BOT, '..', 'shared', 'contracts', 'bot-hot.v1', 'bot-hot.schema.json'), 'utf8'));
  const ajv = new (Ajv2020 as any)({ strict: false }); ajv.addSchema(schema);
  check('it conforms to the contract', ajv.validate({ $ref: `${schema.$id}#/$defs/Rollout` }, doc) && ajv.validate({ $ref: `${schema.$id}#/$defs/SignedRollout` }, env), ajv.errorsText());

  for (const [why, ...args] of [
    ['a setting out of bounds', 'rollout', '--default', '--settings', '{"names":{"claimMinShare":7}}'],
    ['an unknown setting', 'rollout', '--default', '--settings', '{"names":{"constructor":1}}'],
    ['a setting that is the same for every language', 'rollout', '--default', '--settings-by-language', '{"en":{"names":{"claimMinShare":0.7}}}'],
    ['a language value out of bounds', 'rollout', '--default', '--settings-by-language', '{"en":{"teams":{"minAudioSec":99}}}'],
    ['a language that is not a code', 'rollout', '--default', '--settings-by-language', '{"English":{"teams":{"minAudioSec":1}}}'],
    ['a join policy out of bounds', 'rollout', '--default', '--join-policy', '{"google_meet":{"maxKnocks":99}}'],
    ['a retry interval over its longest wait', 'rollout', '--default', '--join-policy', '{"zoom":{"hostNotStartedRetryMs":60000,"hostNotStartedMaxWaitMs":30000}}'],
    ['a value only the deployment sets, though in bounds', 'rollout', '--default', '--settings', '{"capture":{"aloneSilenceWindowMs":600000}}'],
    ['… also for one language', 'rollout', '--variant', 'v1', '--settings-by-language', '{"en":{"capture":{"aloneSilenceWindowMs":600000}}}'],
    ['a never-heard wait below its bounds', 'rollout', '--default', '--settings', '{"capture":{"neverHeardWindowMs":599999}}'],
    ['a never-heard wait above its bounds', 'rollout', '--default', '--settings', '{"capture":{"neverHeardWindowMs":14400001}}'],
    ['a never-heard wait for one language', 'rollout', '--default', '--settings-by-language', '{"en":{"capture":{"neverHeardWindowMs":1200000}}}'],
    ['a bundle nobody published', 'rollout', '--default', '--join', 'join-9'],
    ['a bundle of the other kind', 'rollout', '--default', '--capture', 'join-1'],
    ['a variant that matches nobody', 'rollout', '--variant', 'v2', '--percent', '10'],
    ['more than everyone', 'rollout', '--variant', 'v1', '--percent', '101'],
    ['a name already published', 'publish', 'join', '--version', 'join-1'],
  ] as string[][]) {
    const rev = read().doc.rev;
    check(`${why} is refused and nothing is written`, refused(...args, ...signed).startsWith('bot-hot:') && read().doc.rev === rev);
  }

  run('rollout', '--default', '--settings-by-language', '{"en":{"teams":{"submitIntervalSec":1}}}', ...signed);
  check('one language gets its own value', JSON.stringify(read().doc.default.settings_by_language) === '{"en":{"teams":{"submitIntervalSec":1}}}');

  run('rollout', '--default', '--settings', '{"capture":{"neverHeardWindowMs":1200000}}', ...signed);
  const waits = read();
  check('the never-heard wait is hot: it is signed into the rollout',
    JSON.stringify(waits.doc.default.settings) === '{"capture":{"neverHeardWindowMs":1200000}}'
    && verify(null, Buffer.from(`bot-hot-rollout.v1\n${waits.env.payload}`), createPublicKey(k.trusted_key_entry.ed25519_public_pem), Buffer.from(waits.env.signature, 'base64')));

  // every number of the join policy, moved off its default inside its bounds
  const bounds = JSON.parse(readFileSync(join(BOT, 'modules', 'join', 'src', 'join-policy.bounds.json'), 'utf8')) as Record<string, Record<string, { type: string; default: number; max: number }>>;
  const moved = Object.fromEntries(Object.entries(bounds).map(([platform, fields]) => [platform, Object.fromEntries(Object.entries(fields)
    .filter(([, b]) => b.type === 'int').map(([name, b]) => [name, b.default < b.max ? b.default + 1 : b.default - 1]))]));
  run('rollout', '--default', '--join-policy', JSON.stringify(moved), ...signed);
  check('every number of the join policy can be signed', JSON.stringify(read().doc.default.join_policy) === JSON.stringify(moved));

  run('off', ...signed);
  check('off keeps everything and turns every bot to the image', read().doc.off === true && read().doc.variants.length === 1);
  const revs = read().doc.rev;
  run('rollback', ...signed);
  check('rollback is a new revision with the earlier content, and never switches back on', read().doc.rev === revs + 1 && read().doc.off === true && read().doc.variants.length === 1);

  const kept = join(store, 'rollouts', `rev-${revs}.json`), was = readFileSync(kept);
  writeFileSync(kept, readFileSync(join(store, 'rollouts', 'rev-1.json')));
  check('an older revision put under another number is refused', refused('rollback', '--to-rev', String(revs), ...signed).includes('is revision 1'));
  writeFileSync(kept, was);

  run('on', ...signed);
  check('on is said on its own', read().doc.off === false);

  const next = join(dir, 'next');
  run('rollout', '--default', '--join', 'join-1', '--store', store, '--trust', (() => { const f = join(dir, 'trust.json'); writeFileSync(f, JSON.stringify({ keys })); return f; })(), '--propose', next);
  check('without the key a change is only proposed', JSON.parse(readFileSync(join(next, 'rollout.next.json'), 'utf8')).default.join === 'join-1' && read().doc.default.join === 'image');
  check('there is no store but a folder', refused('status').includes('--store'));
  const tampered = { ...read().env, payload: read().env.payload.replace('"off":false', '"off":true ') };
  writeFileSync(join(store, 'rollout.json'), JSON.stringify(tampered));
  check('a rollout changed in the store is refused', refused('status', ...signed).includes('does not verify'));

  rmSync(dir, { recursive: true, force: true });
  console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
  if (failed) process.exit(1);
})().catch((e) => { console.error(e?.stderr ?? e); process.exit(1); });
