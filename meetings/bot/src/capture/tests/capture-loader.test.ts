/**
 * capture-loader: a signed page capture script is injected only when it offers everything the image's own
 * does. Run: tsx src/capture/tests/capture-loader.test.ts
 */
import { createHash, generateKeyPairSync, sign } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { captureApi, captureExports, loadCaptureScript } from '../capture-loader.js';
import { bundleMessage, type BundleKind } from '../../hot/signed-bundle.js';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}
const { publicKey, privateKey } = generateKeyPairSync('ed25519');
const keys = [{ id: 'k', ed25519_public_pem: publicKey.export({ type: 'spki', format: 'pem' }).toString() }];
const dir = mkdtempSync(join(tmpdir(), 'capture-loader-'));
const imagePath = join(dir, 'image.js');
const script = (names: string[]) => `var VexaBrowserUtils = {${names.map((n) => `${n}: function () {}`).join(', ')}};`;
writeFileSync(imagePath, script(['a', 'b']));

async function load(source: string, o: { kind?: BundleKind; api?: number; image?: string } = {}) {
  const bytes = Buffer.from(source); const api = o.api ?? captureApi();
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  const spec = { version: 'c-1', sha256, url: `https://s.example/b/${sha256}.js`, keyId: 'k', api,
    signature: sign(null, bundleMessage(o.kind ?? 'capture', sha256, 'c-1', api), privateKey).toString('base64') };
  const fetchImpl = (async () => new Response(new Uint8Array(bytes))) as unknown as typeof fetch;
  return loadCaptureScript(spec, { keys, bundleUrls: ['https://s.example/b/'], fetchImpl, imagePath: o.image ?? imagePath, log: () => {} });
}

(async () => {
  {
    const { script: s, report } = await loadCaptureScript(undefined, { imagePath });
    check('none named → the image\'s file, by path, as before', 'path' in s && s.path === imagePath && report.source === 'image' && !report.fallback);
  }
  {
    const src = script(['a', 'b', 'c']);
    const { script: s, report } = await load(src);
    check('signed and complete → its exact source', 'content' in s && s.content === src && report.source === 'bundle');
  }
  const refused: [string, string, Parameters<typeof load>[1], string][] = [
    ['a function the image has is missing', script(['a']), {}, 'missing_exports'],
    ['it does not parse', 'var VexaBrowserUtils = {', {}, 'load_failed'],
    ['it defines nothing', 'var x = 1;', {}, 'missing_exports'],
    ['it never returns', 'for (;;) {}', {}, 'load_failed'],
    ['it was signed as a join module', script(['a', 'b']), { kind: 'join' }, 'bad_signature'],
    ['it is for another surface', script(['a', 'b']), { api: captureApi() + 1 }, 'api_mismatch'],
    ['the image\'s own script cannot be read to compare', script(['a', 'b']), { image: join(dir, 'none.js') }, 'load_failed'],
  ];
  for (const [why, src, o, reason] of refused) {
    const { script: s, report } = await load(src, o);
    check(`${why} → the image's file, ${reason}`, 'path' in s && report.fallback === reason, JSON.stringify(report));
  }
  const built = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'dist', 'browser-utils.global.js');
  if (existsSync(built)) {
    const src = readFileSync(built, 'utf8');
    const names = captureExports(src);
    check(`the image's real script evaluates outside a page (${names.length} functions)`, names.includes('createGmeetCapture') && names.includes('installTeamsCodecGuard'));
    const { script: s, report } = await load(src, { image: built });
    check('… and published as a bundle it is injected byte for byte', 'content' in s && s.content === src, JSON.stringify(report));
  } else console.log('  (dist/browser-utils.global.js is not built: the real script is not checked here)');
  rmSync(dir, { recursive: true, force: true });
  console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
  if (failed) process.exit(1);
})();
