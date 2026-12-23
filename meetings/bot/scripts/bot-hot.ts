#!/usr/bin/env tsx
/**
 * bot-hot — publish hot bot code and choose, per launch, what bots run. Contract: bot-hot.v1.
 *
 *   bot-hot keygen   --id <key-id> --out <dir>
 *   bot-hot build    join|capture --version <name> --out <dir>      build and check a bundle, nothing published
 *   bot-hot publish  join|capture --version <name> [--note …]       add it to the rollout's artifacts
 *   bot-hot rollout  --default | --variant <name>                   what that share of launches runs:
 *                    [--join <version|image>] [--capture <version|image>] [--join-policy <json|@file>] [--settings <json|@file>]
 *                    [--settings-by-language <json|@file>]                        {"en": {"teams": {"submitIntervalSec": 1}}}
 *                    (variant only) [--percent 0-100] [--test-rooms] [--everyone] [--users 1,2] [--workspaces a,b] [--platforms google_meet,teams]
 *   bot-hot rollout  --remove <variant> | --add-test-room <platform>:<id> | --remove-test-room <platform>:<id>
 *   bot-hot off | on                                                every bot runs the image's own code and values | back
 *   bot-hot rollback [--to-rev <n>]                                 an earlier revision again, as a new one
 *   bot-hot status
 *
 * Where: --store <dir>, a folder. Objects:
 *   rollout.json            the signed rollout (SignedRollout), the only thing meeting-api reads
 *   rollouts/rev-<n>.json   every revision ever written; rollback reads these
 *   bundles/<sha256>.js     the code
 * Copying the folder to where a deployment serves it from (meeting-api's VEXA_BOT_HOT_SOURCE, the bots'
 * bundle_urls) is the deployment's own step: this tool talks to no storage service.
 *
 * Before it signs, every value of the rollout is checked against the bounds tables of this checkout
 * (hot/settings.bounds.json, the join module's join-policy.bounds.json): one out of bounds, or one a table
 * marks `hot: false`, is refused and nothing is written.
 *
 * Who signs: --key <private.pem> --key-id <id>. Without a key, a change is only PROPOSED: --propose <dir>
 * gets rollout.next.json (unsigned) and the new bundles/, for whoever holds the key to check and publish.
 */
import { createHash, createPrivateKey, createPublicKey, generateKeyPairSync, sign, verify } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSync } from 'esbuild';
import { normalizeJoinPolicy, JOIN_API_VERSION } from '@vexa/join';
import { captureApi, captureExports } from '../src/capture/capture-loader.js';
import { readSettingBounds, settingOk } from '../src/hot/env.js';
import { bundleMessage, readTrustedKeys, type BundleKind } from '../src/hot/signed-bundle.js';

const BOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const JOIN = resolve(BOT, 'modules', 'join');
const NAME = /^[A-Za-z0-9._-]{1,120}$/;

interface Artifact { kind: BundleKind; sha256: string; api: number; key: string; signature: string; key_id: string; size: number; source: unknown }
interface Run { join?: string; capture?: string; join_policy?: Record<string, unknown>; settings?: Record<string, Record<string, unknown>>; settings_by_language?: Record<string, Record<string, Record<string, unknown>>> }
interface Variant extends Run { name: string; percent: number; match: { test_rooms?: boolean; everyone?: boolean; users?: number[]; workspaces?: string[]; platforms?: string[] } }
interface Rollout { schema: 'bot-hot-rollout.v1'; rev: number; off: boolean; artifacts: Record<string, Artifact>; default: Run; variants: Variant[];
  test_rooms: { platform: string; native_meeting_id: string }[]; updated_at?: string; note?: string | null }

class Refused extends Error {}
const die = (m: string): never => { throw new Refused(m); };

// ── arguments ──
type Args = { _: string[]; [k: string]: string | true | string[] };
function parse(argv: string[]): Args {
  const out: Args = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    if (!argv[i].startsWith('--')) { out._.push(argv[i]); continue; }
    const next = argv[i + 1];
    if (next === undefined || next.startsWith('--')) out[argv[i].slice(2)] = true; else { out[argv[i].slice(2)] = next; i++; }
  }
  return out;
}
const str = (a: Args, k: string): string | undefined => (typeof a[k] === 'string' ? (a[k] as string) : undefined);
const need = (a: Args, k: string): string => str(a, k) ?? die(`--${k} is needed`);
const list = (a: Args, k: string) => str(a, k)?.split(',').map((x) => x.trim()).filter(Boolean);
function json(a: Args, k: string): any {
  const v = str(a, k); if (v === undefined) return undefined;
  try { return JSON.parse(v.startsWith('@') ? readFileSync(v.slice(1), 'utf8') : v); } catch (e) { return die(`--${k} is not JSON: ${(e as Error).message}`); }
}

// ── the store ──
interface Store { get(key: string): Buffer | null; put(key: string, bytes: Buffer): void }
function folder(dir: string): Store {
  return {
    get: (k) => (existsSync(join(dir, k)) ? readFileSync(join(dir, k)) : null),
    put: (k, b) => { mkdirSync(dirname(join(dir, k)), { recursive: true }); writeFileSync(join(dir, k), b); },
  };
}
const storeOf = (a: Args): Store => folder(need(a, 'store'));

// ── the rollout ──
const rolloutMessage = (payload: string) => Buffer.from(`bot-hot-rollout.v1\n${payload}`, 'utf8');
function open(raw: Buffer, trusted: { id: string; ed25519_public_pem: string }[]): Rollout {
  const env = JSON.parse(raw.toString('utf8'));
  const key = trusted.find((k) => k.id === env.key_id) ?? die(`the rollout is signed by ${env.key_id}, a key not known here (--trust <keys.json>)`);
  if (!verify(null, rolloutMessage(env.payload), createPublicKey(key.ed25519_public_pem), Buffer.from(env.signature, 'base64'))) die('the rollout\'s signature does not verify');
  return JSON.parse(env.payload);
}
function trustedOf(a: Args) {
  const keys = str(a, 'trust') ? readTrustedKeys(str(a, 'trust')) : readTrustedKeys();
  if (str(a, 'key')) keys.push({ id: need(a, 'key-id'), ed25519_public_pem: createPublicKey(createPrivateKey(readFileSync(str(a, 'key')!))).export({ type: 'spki', format: 'pem' }).toString() });
  return keys;
}
function current(a: Args): Rollout {
  const raw = storeOf(a).get('rollout.json');
  return raw ? open(raw, trustedOf(a)) : { schema: 'bot-hot-rollout.v1', rev: 0, off: false, artifacts: {}, default: { join: 'image', capture: 'image' }, variants: [], test_rooms: [] };
}

function checkRun(doc: Rollout, r: Run, where: string): void {
  for (const kind of ['join', 'capture'] as const) {
    const v = r[kind];
    if (v === undefined || v === 'image') continue;
    if (!Object.hasOwn(doc.artifacts, v) || doc.artifacts[v].kind !== kind) die(`${where}.${kind}: no published ${kind} bundle named ${v}`);
  }
  if (r.join_policy !== undefined) {
    const { problems } = normalizeJoinPolicy(r.join_policy);
    if (problems.length) die(`${where}: ${problems.join('; ')}`);
    const table = JSON.parse(readFileSync(join(JOIN, 'src', 'join-policy.bounds.json'), 'utf8'));
    for (const [platform, fields] of Object.entries(r.join_policy)) {
      for (const name of Object.keys(fields as object)) {
        if (table[platform]?.[name]?.hot === false) die(`${where}.join_policy.${platform}.${name}: set by the deployment's environment, never by a rollout`);
      }
    }
  }
  checkSettings(r.settings, `${where}.settings`, false);
  for (const [code, own] of Object.entries(r.settings_by_language ?? {})) {
    if (!/^[a-z]{2,3}$/.test(code)) die(`${where}.settings_by_language.${code}: not a language code`);
    checkSettings(own, `${where}.settings_by_language.${code}`, true);
  }
}
function checkSettings(given: Run['settings'], where: string, language: boolean): void {
  const table = readSettingBounds();
  for (const [group, fields] of Object.entries(given ?? {})) {
    for (const [name, value] of Object.entries(fields ?? {})) {
      const b = Object.hasOwn(table, group) && Object.hasOwn(table[group], name) ? table[group][name] : die(`${where}.${group}.${name}: no such setting`);
      if (b.hot === false) die(`${where}.${group}.${name}: set by the deployment's environment, never by a rollout`);
      if (language && !b.per_language) die(`${where}.${group}.${name}: the same for every language`);
      if (!settingOk(b, value)) die(`${where}.${group}.${name}=${JSON.stringify(value)}: out of bounds`);
    }
  }
}
export function checkRollout(doc: Rollout): void {
  checkRun(doc, doc.default, 'default');
  const seen = new Set<string>();
  for (const v of doc.variants) {
    if (!/^[A-Za-z0-9._-]{1,60}$/.test(v.name) || v.name === 'default') die(`variant name ${v.name}`);
    if (seen.has(v.name)) die(`two variants named ${v.name}`);
    seen.add(v.name);
    if (!Number.isInteger(v.percent) || v.percent < 0 || v.percent > 100) die(`variant ${v.name}: --percent 0..100`);
    const m = v.match;
    if (!(m.test_rooms || m.everyone || m.users?.length || m.workspaces?.length)) die(`variant ${v.name}: needs --test-rooms, --users, --workspaces or --everyone`);
    checkRun(doc, v, `variant ${v.name}`);
  }
}

/** The next revision: signed and stored, or (no key) written to --propose for the key's holder. */
function write(a: Args, doc: Rollout, note: string, bundles: Record<string, Buffer> = {}): Rollout {
  checkRollout(doc);
  const next: Rollout = { ...doc, rev: doc.rev + 1, updated_at: new Date().toISOString(), note: str(a, 'note') ?? note };
  const payload = JSON.stringify(next);
  if (!str(a, 'key')) {
    const out = folder(str(a, 'propose') ?? die('--key <private.pem> --key-id <id> to publish, or --propose <dir> to propose'));
    for (const [k, b] of Object.entries(bundles)) out.put(k, b);
    out.put('rollout.next.json', Buffer.from(`${JSON.stringify(next, null, 2)}\n`));
    console.error(`proposed rev ${next.rev}: ${next.note}`);
    return next;
  }
  const store = storeOf(a);
  const envelope = Buffer.from(`${JSON.stringify({ payload, signature: sign(null, rolloutMessage(payload), createPrivateKey(readFileSync(need(a, 'key')))).toString('base64'), key_id: need(a, 'key-id') })}\n`);
  for (const [k, b] of Object.entries(bundles)) store.put(k, b);
  store.put(`rollouts/rev-${next.rev}.json`, envelope);       // history first: rollback can always find it
  store.put('rollout.json', envelope);
  console.error(`rev ${next.rev}: ${next.note}`);
  return next;
}

// ── bundles ──
function git(...args: string[]): string { try { return execFileSync('git', ['-C', BOT, ...args], { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim(); } catch { return ''; } }
function build(kind: string | undefined, version: string): { kind: BundleKind; version: string; bytes: Buffer; sha256: string; api: number; source: unknown } {
  if (!NAME.test(version) || version === 'image') die(`--version must be 1-120 of [A-Za-z0-9._-], not "image": ${version}`);
  let bytes: Buffer, api: number;
  if (kind === 'join') {
    bytes = Buffer.from(buildSync({
      entryPoints: [join(JOIN, 'src', 'index.ts')], bundle: true, platform: 'node', format: 'cjs', target: 'node20', write: false, legalComments: 'none', logLevel: 'silent',
      external: ['playwright', 'playwright-core', 'playwright-extra', 'puppeteer-extra-plugin-stealth'],
      define: { __JOIN_BUNDLE_VERSION__: JSON.stringify(version) },
    }).outputFiles[0].contents);
    const m: { exports: any } = { exports: {} };                                  // evaluated once, as the bot will
    new Function('module', 'exports', 'require', bytes.toString('utf8'))(m, m.exports, createRequire(join(JOIN, 'package.json')));
    if (m.exports.JOIN_API_VERSION !== JOIN_API_VERSION || m.exports.JOIN_BUNDLE_VERSION !== version) die('the join bundle does not report its own version');
    api = m.exports.JOIN_API_VERSION;
  } else if (kind === 'capture') {
    const file = join(BOT, 'dist', 'browser-utils.global.js');
    if (!existsSync(file)) die('build the bot first (pnpm --filter "@vexa/bot..." build): the capture script is dist/browser-utils.global.js');
    bytes = readFileSync(file);
    if (!captureExports(bytes.toString('utf8')).length) die('the capture script defines no window.VexaBrowserUtils');
    api = captureApi();
  } else return die('build/publish join|capture');
  return { kind, version, bytes, api, sha256: createHash('sha256').update(bytes).digest('hex'), source: { commit: git('rev-parse', 'HEAD'), dirty: git('status', '--porcelain', '--', '.', '../meeting-api', '../desktop', '../transcription') !== '' } };
}

// ── commands ──
const commands: Record<string, (a: Args) => unknown> = {
  keygen(a) {
    const id = need(a, 'id'), out = need(a, 'out');
    const { publicKey, privateKey } = generateKeyPairSync('ed25519');
    mkdirSync(out, { recursive: true, mode: 0o700 });
    const file = join(out, `${id}.private.pem`);
    if (existsSync(file)) die(`${file} exists`);
    writeFileSync(file, privateKey.export({ type: 'pkcs8', format: 'pem' }), { mode: 0o600 });
    return { private_key_file: file, trusted_key_entry: { id, ed25519_public_pem: publicKey.export({ type: 'spki', format: 'pem' }).toString() } };
  },
  build(a) {
    const { bytes, ...b } = build(a._[1], need(a, 'version'));
    folder(need(a, 'out')).put(`${b.sha256}.js`, bytes);
    return { ...b, size: bytes.length };
  },
  publish(a) {
    const b = build(a._[1], need(a, 'version'));
    const doc = current(a);
    const key = `bundles/${b.sha256}.js`;
    if (Object.hasOwn(doc.artifacts, b.version)) die(`${b.version} is already published; a bundle's name is never reused`);
    const signature = str(a, 'key') ? sign(null, bundleMessage(b.kind, b.sha256, b.version, b.api), createPrivateKey(readFileSync(str(a, 'key')!))).toString('base64') : 'UNSIGNED';
    doc.artifacts[b.version] = { kind: b.kind, sha256: b.sha256, api: b.api, key, signature, key_id: str(a, 'key') ? need(a, 'key-id') : 'UNSIGNED', size: b.bytes.length, source: b.source };
    const next = write(a, doc, `publish ${b.kind} ${b.version}`, { [key]: b.bytes });
    return { rev: next.rev, version: b.version, sha256: b.sha256 };
  },
  rollout(a) {
    const doc = current(a);
    const room = str(a, 'add-test-room') ?? str(a, 'remove-test-room');
    if (room) {
      const [platform, ...rest] = room.split(':'); const native_meeting_id = rest.join(':');
      if (!platform || !native_meeting_id) die('a test room is <platform>:<meeting id>');
      doc.test_rooms = doc.test_rooms.filter((r) => r.platform !== platform || r.native_meeting_id !== native_meeting_id);
      if (a['add-test-room']) doc.test_rooms.push({ platform, native_meeting_id });
      return { rev: write(a, doc, `test rooms: ${doc.test_rooms.length}`).rev };
    }
    if (str(a, 'remove')) {
      const left = doc.variants.filter((v) => v.name !== str(a, 'remove'));
      if (left.length === doc.variants.length) die(`no variant ${str(a, 'remove')}`);
      doc.variants = left;
      return { rev: write(a, doc, `remove variant ${str(a, 'remove')}`).rev };
    }
    const name = str(a, 'variant');
    if (!name && !a.default) die('rollout needs --default, --variant <name>, --remove, --add-test-room or --remove-test-room');
    const run: Run = {
      ...(str(a, 'join') ? { join: str(a, 'join') } : {}), ...(str(a, 'capture') ? { capture: str(a, 'capture') } : {}),
      ...(str(a, 'join-policy') ? { join_policy: json(a, 'join-policy') } : {}), ...(str(a, 'settings') ? { settings: json(a, 'settings') } : {}),
      ...(str(a, 'settings-by-language') ? { settings_by_language: json(a, 'settings-by-language') } : {}),
    };
    if (!name) {
      doc.default = { ...doc.default, ...run };
      return { rev: write(a, doc, 'default').rev, default: doc.default };
    }
    const at = doc.variants.findIndex((v) => v.name === name);
    const was: Variant = at >= 0 ? doc.variants[at] : { name, percent: 0, match: {} };
    const match = { ...was.match, ...(a['test-rooms'] ? { test_rooms: true } : {}), ...(a.everyone ? { everyone: true } : {}),
      ...(list(a, 'users') ? { users: list(a, 'users')!.map(Number) } : {}), ...(list(a, 'workspaces') ? { workspaces: list(a, 'workspaces') } : {}),
      ...(list(a, 'platforms') ? { platforms: list(a, 'platforms') } : {}) };
    const v: Variant = { ...was, ...run, match, percent: str(a, 'percent') ? Number(str(a, 'percent')) : was.percent };
    if (at >= 0) doc.variants[at] = v; else doc.variants.push(v);                  // the first match wins: order is precedence
    return { rev: write(a, doc, `variant ${name}: ${v.percent}%`).rev, variant: v };
  },
  off(a) { return { rev: write(a, { ...current(a), off: true }, 'off: every bot runs the image\'s own').rev }; },
  on(a) { return { rev: write(a, { ...current(a), off: false }, 'on').rev }; },
  rollback(a) {
    const doc = current(a);
    const to = str(a, 'to-rev') ? Number(str(a, 'to-rev')) : doc.rev - 1;
    const raw = storeOf(a).get(`rollouts/rev-${to}.json`) ?? die(`revision ${to} is not in the history`);
    const old = open(raw, trustedOf(a));
    if (old.rev !== to) die(`the history's revision ${to} is revision ${old.rev}: the store was changed`);
    return { rev: write(a, { ...old, off: doc.off, rev: doc.rev, artifacts: { ...old.artifacts, ...doc.artifacts } }, `rollback to rev ${to}`).rev };
  },
  status(a) { return current(a); },
};

const args = parse(process.argv.slice(2));
try {
  const run = commands[args._[0]];
  if (!run) { console.error(readFileSync(fileURLToPath(import.meta.url), 'utf8').split('*/')[0].split('\n').slice(2).map((l) => l.replace(/^ \* ?/, '')).join('\n')); process.exit(2); }
  console.log(JSON.stringify(run(args), null, 2));
} catch (e) {
  console.error(`bot-hot: ${(e as Error).message}`);
  process.exit(e instanceof Refused ? 2 : 1);
}
