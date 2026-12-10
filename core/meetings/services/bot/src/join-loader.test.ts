/**
 * join-loader: a named bundle runs only when it is signed by a key the image trusts and is the bytes
 * that were named; every other case runs the baked module and says why.
 *
 * Run: tsx src/join-loader.test.ts
 */
import { createHash, generateKeyPairSync, sign } from 'node:crypto';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import * as baked from '@vexa/join';
import { loadJoinModule, bundleMessage, bundleUrlRefusal, readBundleUrls, legacyJoinPolicyFromEnv, REQUIRED_EXPORTS, type TrustedKey } from './join-loader.js';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}

const { publicKey, privateKey } = generateKeyPairSync('ed25519');
const other = generateKeyPairSync('ed25519');
const keys: TrustedKey[] = [{ id: 'test-key', ed25519_public_pem: publicKey.export({ type: 'spki', format: 'pem' }).toString() }];
const API = baked.JOIN_API_VERSION;
const require_ = createRequire(import.meta.url);
const JOIN_DEPS = Object.keys(require_(join(dirname(dirname(require_.resolve('@vexa/join'))), 'package.json')).dependencies ?? {});

function bundleSource(version: string, api = API, omit: string[] = []): Buffer {
  const lines = REQUIRED_EXPORTS.filter((k) => !omit.includes(k)).map((k) =>
    k === 'JOIN_API_VERSION' ? `exports.JOIN_API_VERSION = ${api};`
      : k === 'JOIN_BUNDLE_VERSION' ? `exports.JOIN_BUNDLE_VERSION = ${JSON.stringify(version)};`
        : k === 'AdmissionError' ? 'exports.AdmissionError = class AdmissionError extends Error {};'
          : `exports.${k} = function ${k}() { return "from-bundle"; };`);
  // proves the bundle resolves its deps from the baked package: each runtime dependency @vexa/join
  // declares is required from inside the bundle and must resolve to the image's copy
  for (const dep of JOIN_DEPS) lines.push(`require(${JSON.stringify(dep)});`);
  lines.push('exports.depsResolved = true;');
  return Buffer.from(lines.join('\n'));
}
function spec(bytes: Buffer, version: string, opts: { api?: number; key?: any; keyId?: string; sha?: string } = {}) {
  const sha256 = opts.sha ?? createHash('sha256').update(bytes).digest('hex');
  const api = opts.api ?? API;
  const signature = sign(null, bundleMessage(sha256, version, api), opts.key ?? privateKey).toString('base64');
  return { version, sha256, url: `https://objects.example/join-bundles/bundles/${sha256}.js?X-Amz-Signature=s`, signature, keyId: opts.keyId ?? 'test-key', api };
}
const serve = (bytes: Buffer, status = 200) => (async () => ({
  ok: status === 200, status, headers: { get: () => String(bytes.length) },
  arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length),
})) as unknown as typeof fetch;
const BUNDLE_URLS = ['https://objects.example/join-bundles/bundles/'];
const quiet = { log: () => {}, bundleUrls: BUNDLE_URLS };

(async () => {
  {
    const r = await loadJoinModule({}, { keys, ...quiet });
    check('no bundle named → baked, no fallback', r.join === baked && r.report.source === 'baked' && !r.report.fallback);
  }
  {
    const bytes = bundleSource('v-good');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-good') }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('signed + matching → the bundle runs', r.report.source === 'bundle' && r.report.version === 'v-good' && (r.join as any).joinMeeting() === 'from-bundle', JSON.stringify(r.report));
    check(`… resolving @vexa/join's own dependencies (${JOIN_DEPS.join(', ')}) from the image`, JOIN_DEPS.length > 0 && (r.join as any).depsResolved === true);
  }
  {
    const bytes = bundleSource('v-bad-sig');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-bad-sig', { key: other.privateKey }) }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('signed by a key the image does not hold → baked, bad_signature', r.join === baked && r.report.fallback === 'bad_signature', JSON.stringify(r.report));
  }
  {
    const bytes = bundleSource('v-tamper');
    const s = spec(bytes, 'v-tamper');
    const tampered = Buffer.concat([bytes, Buffer.from('\nexports.joinMeeting = () => "evil";')]);
    const r = await loadJoinModule({ joinBundle: s }, { keys, fetchImpl: serve(tampered), ...quiet });
    check('bytes changed after signing → baked, sha256_mismatch', r.join === baked && r.report.fallback === 'sha256_mismatch');
  }
  {
    const bytes = bundleSource('v-tamper2');
    const tampered = Buffer.concat([bytes, Buffer.from('\n// x')]);
    // the attacker re-hashes but cannot re-sign
    const sha256 = createHash('sha256').update(tampered).digest('hex');
    const s = { ...spec(bytes, 'v-tamper2'), sha256, url: `https://objects.example/join-bundles/bundles/${sha256}.js` };
    const r = await loadJoinModule({ joinBundle: s }, { keys, fetchImpl: serve(tampered), ...quiet });
    check('re-hashed but not re-signed → baked, bad_signature', r.join === baked && r.report.fallback === 'bad_signature');
  }
  {
    const bytes = bundleSource('v-key');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-key', { keyId: 'someone-elses' }) }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('a key id the image does not list → baked, untrusted_key', r.join === baked && r.report.fallback === 'untrusted_key');
  }
  {
    const bytes = bundleSource('v-404');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-404') }, { keys, fetchImpl: serve(bytes, 404), ...quiet });
    check('download refused → baked, download_failed', r.join === baked && r.report.fallback === 'download_failed' && r.report.fallback_detail === 'HTTP 404');
  }
  {
    const bytes = bundleSource('v-throw');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-throw') }, { keys, fetchImpl: (async () => { throw new Error('ECONNREFUSED'); }) as any, ...quiet });
    check('network error → baked, download_failed', r.join === baked && r.report.fallback === 'download_failed');
  }
  {
    const bytes = bundleSource('v-api', API + 1);
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-api', { api: API + 1 }) }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('a bundle for another join api → baked, api_mismatch', r.join === baked && r.report.fallback === 'api_mismatch');
  }
  {
    const bytes = bundleSource('v-miss', API, ['leaveZoomMeeting']);
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-miss') }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('an export the bot calls is missing → baked, missing_exports', r.join === baked && r.report.fallback === 'missing_exports' && r.report.fallback_detail === 'leaveZoomMeeting');
  }
  {
    const bytes = bundleSource('v-other-name');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-named') }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('the bundle reports another version → baked, version_mismatch', r.join === baked && r.report.fallback === 'version_mismatch');
  }
  {
    const bytes = Buffer.from('this is not javascript (');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-syntax') }, { keys, fetchImpl: serve(bytes), ...quiet });
    check('signed but does not evaluate → baked, load_failed', r.join === baked && r.report.fallback === 'load_failed');
  }
  {
    const bytes = bundleSource('v-big');
    const r = await loadJoinModule({ joinBundle: spec(bytes, 'v-big') }, { keys, fetchImpl: serve(bytes), maxBytes: 10, ...quiet });
    check('over the size limit → baked, too_large', r.join === baked && r.report.fallback === 'too_large');
  }
  {
    const r = await loadJoinModule({ joinBundle: spec(bundleSource('v-nokeys'), 'v-nokeys') }, { keys: [], fetchImpl: serve(bundleSource('v-nokeys')), ...quiet });
    check('an image with no trusted keys runs only the baked module', r.join === baked && r.report.fallback === 'untrusted_key');
  }
  {
    // the URL allow-list (join-bundle-keys.json bundle_urls): checked before any download, redirects refused
    const bytes = bundleSource('v-url');
    const good = spec(bytes, 'v-url');
    const sha = good.sha256;
    const fetched: string[] = [];
    const counting = (async (u: string, init: any) => { fetched.push(`${u} redirect=${init?.redirect}`); return (serve(bytes) as any)(); }) as unknown as typeof fetch;
    const r0 = await loadJoinModule({ joinBundle: good }, { keys, fetchImpl: counting, ...quiet });
    check('an allowed URL is fetched, never following a redirect', r0.report.source === 'bundle' && fetched.length === 1 && fetched[0].endsWith('redirect=error'), fetched.join());
    const refusedUrls: [string, string][] = [
      ['another host', `https://evil.example/join-bundles/bundles/${sha}.js`],
      ['another port', `https://objects.example:8443/join-bundles/bundles/${sha}.js`],
      ['http for https', `http://objects.example/join-bundles/bundles/${sha}.js`],
      ['outside the prefix', `https://objects.example/join-bundles/other/${sha}.js`],
      ['a look-alike prefix', `https://objects.example/join-bundles/bundles-x/${sha}.js`],
      ['dot segments out of the prefix', `https://objects.example/join-bundles/bundles/../../x/${sha}.js`],
      ['credentials in the URL', `https://u:p@objects.example/join-bundles/bundles/${sha}.js`],
      ['a path naming another bundle', `https://objects.example/join-bundles/bundles/${'0'.repeat(64)}.js`],
      ['not http(s)', `file:///join-bundles/bundles/${sha}.js`],
    ];
    for (const [why, url] of refusedUrls) {
      fetched.length = 0;
      const r = await loadJoinModule({ joinBundle: { ...good, url } }, { keys, fetchImpl: counting, ...quiet });
      check(`URL ${why} → baked, url_not_allowed, nothing downloaded`, r.join === baked && r.report.fallback === 'url_not_allowed' && fetched.length === 0, r.report.fallback_detail);
    }
    fetched.length = 0;
    const r1 = await loadJoinModule({ joinBundle: good }, { keys, fetchImpl: counting, log: () => {}, bundleUrls: [] });
    check('an image with no bundle_urls downloads nothing', r1.report.fallback === 'url_not_allowed' && fetched.length === 0);
    check('the repository image allows no bundle URL (a deployment adds its own)', readBundleUrls().length === 0);
    check('a prefix without a trailing slash still means that directory',
      bundleUrlRefusal(`https://objects.example/join-bundles/bundles/${sha}.js`, sha, ['https://objects.example/join-bundles/bundles']) === null
      && bundleUrlRefusal(`https://objects.example/join-bundles/bundles-x/${sha}.js`, sha, ['https://objects.example/join-bundles/bundles']) !== null);
  }
  {
    check('legacy env → a google_meet policy', JSON.stringify(legacyJoinPolicyFromEnv({ VEXA_GOOGLE_JOIN_MAX_KNOCKS: '5', VEXA_GOOGLE_REKNOCK_BACKOFF_MS: '1000, 2000', VEXA_GOOGLE_REKNOCK_WIPE: 'true' }))
      === JSON.stringify({ google_meet: { maxKnocks: 5, reknockBackoffMs: [1000, 2000], reknockWipe: true } }));
    check('no legacy env → no policy (module defaults)', legacyJoinPolicyFromEnv({}) === undefined);
  }
  console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
  if (failed) process.exit(1);
})();
