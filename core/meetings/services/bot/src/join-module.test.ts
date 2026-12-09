/**
 * join-module: a join bundle runs only when its URL, hash, signature and interface all check out;
 * every other case runs the baked-in join and names why.
 *
 * Run: tsx src/join-module.test.ts
 */
import { createHash, generateKeyPairSync, sign } from 'node:crypto';
import { createRequire } from 'node:module';
import * as baked from '@vexa/join';
import {
  BAKED_VERSION, loadJoinModule, readTrustFile, signedMessage, urlAllowed, withJoinBundleReport,
  type JoinBundleRef, type LoadOptions, type TrustFile,
} from './join-module.js';
import type { LifecycleEvent } from './contracts.js';

let passed = 0, failed = 0;
const check = (name: string, cond: boolean, extra?: unknown) => {
  if (cond) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${extra !== undefined ? ` — ${JSON.stringify(extra)}` : ''}`); failed++; }
};

const PREFIX = 'https://objects.example.com/vexa-bucket/join-bundles/';
const pair = () => {
  const { privateKey, publicKey } = generateKeyPairSync('ed25519');
  return { privateKey, pem: publicKey.export({ type: 'spki', format: 'pem' }).toString() };
};
const ours = pair();
const theirs = pair();
const trust: TrustFile = { keys: [{ id: 'test-key', pem: ours.pem }], url_prefixes: [PREFIX] };
const requireFrom = createRequire(import.meta.url).resolve('@vexa/join');

/** A bundle that is the baked module plus a marker (or whatever `body` says). */
function bundle(body = "module.exports = Object.assign({}, require('./index.js'), { BUNDLE_MARKER: 'from-bundle' });",
  key = ours.privateKey) {
  const bytes = Buffer.from(body, 'utf8');
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  const ref: JoinBundleRef = {
    id: sha256.slice(0, 16), url: `${PREFIX}${sha256}.js?X-Amz-Signature=abc`, sha256,
    sig: sign(null, signedMessage(sha256), key).toString('base64'),
  };
  return { bytes, ref };
}

function serve(bytes: Buffer, status = 200): LoadOptions['fetchImpl'] {
  return async () => ({
    ok: status >= 200 && status < 300, status,
    headers: { get: (h: string) => (h === 'content-length' ? String(bytes.length) : null) },
    arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length) as ArrayBuffer,
  });
}

const quiet = { log: () => {}, trust, requireFrom, imageVersion: 'img-test' };

console.log('\n=== join-module: no bundle → the baked-in join ===');
{
  const r = await loadJoinModule(undefined, quiet);
  check('no joinBundle → baked module', r.mod === baked);
  check('report says baked-in, no reason', r.report.version === BAKED_VERSION && r.report.source === 'baked' && !r.report.fallback_reason);
  check('report names the image', r.report.image === 'img-test');
}

console.log('\n=== join-module: a good bundle runs ===');
{
  const b = bundle();
  const r = await loadJoinModule(b.ref, { ...quiet, fetchImpl: serve(b.bytes) });
  check('the bundle module is used', (r.mod as unknown as Record<string, unknown>).BUNDLE_MARKER === 'from-bundle', r.report);
  check('report: version = bundle id, source bundle', r.report.version === b.ref.id && r.report.source === 'bundle');
  check('report: key id and load time', r.report.key_id === 'test-key' && typeof r.report.load_ms === 'number');
  check('the bundle exposes joinMeeting', typeof r.mod.joinMeeting === 'function');
}

console.log('\n=== join-module: every failure runs the baked-in join and says why ===');
const expectFallback = async (name: string, ref: JoinBundleRef, opts: LoadOptions, reason: string) => {
  const r = await loadJoinModule(ref, { ...quiet, ...opts });
  check(`${name} → baked (${reason})`, r.mod === baked && r.report.version === BAKED_VERSION
    && r.report.fallback_reason === reason && r.report.requested === ref.id, r.report);
};
{
  const b = bundle();
  await expectFallback('another host', { ...b.ref, url: `https://evil.example.net/vexa-bucket/join-bundles/${b.ref.sha256}.js` }, { fetchImpl: serve(b.bytes) }, 'url_not_allowed');
  await expectFallback('a path climbing out of the prefix', { ...b.ref, url: `${PREFIX}../../other/${b.ref.sha256}.js` }, { fetchImpl: serve(b.bytes) }, 'url_not_allowed');
  await expectFallback('userinfo in the URL', { ...b.ref, url: `https://x:y@objects.example.com/vexa-bucket/join-bundles/${b.ref.sha256}.js` }, { fetchImpl: serve(b.bytes) }, 'url_not_allowed');
  await expectFallback('http instead of https', { ...b.ref, url: b.ref.url.replace('https:', 'http:') }, { fetchImpl: serve(b.bytes) }, 'url_not_allowed');
  await expectFallback('HTTP 404', b.ref, { fetchImpl: serve(b.bytes, 404) }, 'download');
  await expectFallback('network error', b.ref, { fetchImpl: async () => { throw new Error('ECONNREFUSED'); } }, 'download');
  await expectFallback('over the size cap', b.ref, { fetchImpl: serve(b.bytes), maxBytes: 10 }, 'too_large');
  await expectFallback('bytes that hash elsewhere', b.ref, { fetchImpl: serve(Buffer.from('module.exports = {}')) }, 'hash_mismatch');
  const forged = bundle(undefined, theirs.privateKey);
  await expectFallback('a signature by an untrusted key', forged.ref, { fetchImpl: serve(forged.bytes) }, 'bad_signature');
  await expectFallback('a signature for another hash', { ...b.ref, sig: bundle('module.exports = 1').ref.sig }, { fetchImpl: serve(b.bytes) }, 'bad_signature');
  await expectFallback('an image with no keys', b.ref, { fetchImpl: serve(b.bytes), trust: { ...trust, keys: [] } }, 'no_trusted_key');
  const broken = bundle('module.exports = (;');
  await expectFallback('a signed bundle that does not evaluate', broken.ref, { fetchImpl: serve(broken.bytes) }, 'load_error');
  const throws = bundle("throw new Error('boom at load')");
  await expectFallback('a signed bundle that throws at load', throws.ref, { fetchImpl: serve(throws.bytes) }, 'load_error');
  const newer = bundle("module.exports = Object.assign({}, require('./index.js'), { JOIN_API_VERSION: 999 });");
  await expectFallback('another JOIN_API_VERSION', newer.ref, { fetchImpl: serve(newer.bytes) }, 'interface_mismatch');
  const partial = bundle("const m = Object.assign({}, require('./index.js')); delete m.leaveGoogleMeet; module.exports = m;");
  await expectFallback('a missing export', partial.ref, { fetchImpl: serve(partial.bytes) }, 'interface_mismatch');
}

console.log('\n=== join-module: URL prefixes ===');
check('prefix match', urlAllowed(`${PREFIX}abc.js?x=1`, [PREFIX]));
check('a prefix must end in /', !urlAllowed(`${PREFIX}abc.js`, [PREFIX.slice(0, -1)]));
check('a sibling bucket does not match', !urlAllowed('https://objects.example.com/vexa-bucket-evil/join-bundles/a.js', [PREFIX]));
check('encoded traversal stays inside', urlAllowed(`${PREFIX}%2e%2e/a.js`, [PREFIX]) === new URL(`${PREFIX}%2e%2e/a.js`).pathname.startsWith('/vexa-bucket/join-bundles/'));

console.log('\n=== join-module: the trust file baked into the image ===');
{
  const t = readTrustFile();
  check('parses, with https URL prefixes ending in /', t.url_prefixes.length > 0 && t.url_prefixes.every((p) => p.startsWith('https://') && p.endsWith('/')));
  check('every key is an SPKI public key (never a private one)', t.keys.every((k) => k.pem.includes('BEGIN PUBLIC KEY') && !k.pem.includes('PRIVATE')));
}

console.log('\n=== join-module: every lifecycle event carries the report once known ===');
{
  const seen: LifecycleEvent[] = [];
  let report: ReturnType<typeof Object> | undefined;
  const sink = withJoinBundleReport({
    emit: async (e) => { seen.push(e); },
    emitReachable: async (e) => { seen.push(e); return 'reachable'; },
  }, () => report as never);
  await sink.emit({ connection_id: 'c', status: 'joining' });
  report = { version: BAKED_VERSION, source: 'baked', fallback_reason: 'bad_signature', requested: 'abcd' };
  const reach = await sink.emitReachable!({ connection_id: 'c', status: 'joining' });
  await sink.emit({ connection_id: 'c', status: 'failed' });
  check('before the load settles, no field', seen[0].join_bundle === undefined);
  check('emitReachable passes through and is tagged', reach === 'reachable' && seen[1].join_bundle?.fallback_reason === 'bad_signature');
  check('terminal event tagged', seen[2].join_bundle?.version === BAKED_VERSION);
  const plain = withJoinBundleReport({ emit: async () => {} }, () => undefined);
  check('a sink without emitReachable stays without it', plain.emitReachable === undefined);
}

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
