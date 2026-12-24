/**
 * The launch's hot configuration (bot-hot.v1), read before any other module of the bot.
 *
 * meeting-api may send `VEXA_BOT_HOT_CONFIG` beside the invocation. Its `settings` are applied HERE, by
 * setting the environment variable each setting stands for (hot/settings.bounds.json): the lanes read
 * those variables when their modules load, so this file must be the FIRST import of index.ts and must
 * import nothing from the bot outside this folder, nor the @vexa lanes.
 *
 * It can never stop a bot: no variable, a malformed document or a value out of bounds leaves the
 * image's own value in place, and the report names what was dropped. This bot is the last check on
 * the bounds: a value the table marks `hot: false` is never taken from a launch. Only variables named in the table
 * can be set, so a document cannot reach any other part of the environment.
 *
 * `joinPolicy` is held the same way to the join module's own table (join-policy.ts).
 *
 * `settingsByLanguage` gives one language its own transcription window. The lanes take those values
 * (`envByLanguage`) when the meeting's language is known, so nothing of them goes into the environment.
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isObject, type HotValues } from './types.js';
import { readJoinPolicy } from './join-policy.js';

export interface HotBundleSpec { version: string; sha256: string; url: string; signature: string; keyId: string; api: number }

export interface HotLaunch {
  /** the document arrived and was read; false: this launch runs the image as it is */
  received: boolean;
  joinPolicy?: HotValues;
  join?: HotBundleSpec;
  capture?: HotBundleSpec;
  /** the settings applied */
  settings: HotValues;
  /** the settings one language has of its own, by language code */
  settingsByLanguage: Record<string, HotValues>;
  /** the same, as the variables they stand for: language code → variable → value */
  envByLanguage: Record<string, Record<string, string>>;
  problems: string[];
}

export interface SettingBound {
  env: string; type: 'number' | 'int' | 'enum' | 'string_list'; default: unknown;
  per_language?: boolean; hot?: boolean; off?: number; min?: number; max?: number; values?: string[]; max_items?: number; item_min?: number; item_max?: number;
}

/** dist/ or src/ → the package root */
export const HOT_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'hot');

export function readSettingBounds(): Record<string, Record<string, SettingBound>> {
  return JSON.parse(readFileSync(join(HOT_DIR, 'settings.bounds.json'), 'utf8'));
}

export function settingOk(b: SettingBound, v: unknown): boolean {
  switch (b.type) {
    case 'number':
    case 'int':
      return typeof v === 'number' && Number.isFinite(v) && (b.type === 'number' || Number.isInteger(v))
        && (v === b.off || (v >= (b.min ?? -Infinity) && v <= (b.max ?? Infinity)));
    case 'enum':
      return typeof v === 'string' && (b.values ?? []).includes(v);
    case 'string_list':
      return Array.isArray(v) && v.length <= (b.max_items ?? 0) && v.every((s) =>
        typeof s === 'string' && s.trim().length >= (b.item_min ?? 1) && s.length <= (b.item_max ?? 0)
        && !/[\u0000-\u001f]|\p{Surrogate}/u.test(s));
    default:
      return false;
  }
}

export function bundleOf(v: unknown, name: string, problems: string[]): HotBundleSpec | undefined {
  if (v === undefined) return undefined;
  if (isObject(v) && ['version', 'sha256', 'url', 'signature', 'keyId'].every((k) => typeof v[k] === 'string' && v[k] !== '')
    && Number.isInteger(v.api) && /^[0-9a-f]{64}$/.test(v.sha256 as string)) return v as unknown as HotBundleSpec;
  problems.push(`${name}: not a bundle`);
  return undefined;
}

const LANGUAGE = /^[a-z]{2,3}$/;

/** Hold `given` (group → name → value) to the table: each accepted value goes to `set`, every other is named. */
function readSettings(given: unknown, where: string, language: boolean, problems: string[], set: (env: string, text: string) => void): HotValues {
  const table = readSettingBounds();
  const out: HotValues = {};
  for (const [group, values] of Object.entries(isObject(given) ? given : {})) {
    const fields = Object.hasOwn(table, group) ? table[group] : undefined;
    if (!fields || !isObject(values)) { problems.push(`${where}.${group}: unknown group`); continue; }
    for (const [name, value] of Object.entries(values)) {
      const b = Object.hasOwn(fields, name) ? fields[name] : undefined;
      if (!b) { problems.push(`${where}.${group}.${name}: unknown setting`); continue; }
      if (b.hot === false) { problems.push(`${where}.${group}.${name}: set by the deployment, never by a launch`); continue; }
      if (language && !b.per_language) { problems.push(`${where}.${group}.${name}: the same for every language`); continue; }
      if (!settingOk(b, value)) { problems.push(`${where}.${group}.${name}=${JSON.stringify(value).slice(0, 80)}: out of bounds`); continue; }
      set(b.env, b.type === 'string_list' ? JSON.stringify(value) : String(value));
      (out[group] ??= {})[name] = value;
    }
  }
  return out;
}

/** Read the document and apply its settings to `env`. Never throws. */
export function applyHotConfig(env: NodeJS.ProcessEnv, log: (m: string) => void = (m) => console.log(m)): HotLaunch {
  const raw = env.VEXA_BOT_HOT_CONFIG;
  const out: HotLaunch = { received: false, settings: {}, settingsByLanguage: {}, envByLanguage: {}, problems: [] };
  if (!raw || !raw.trim()) return out;
  out.received = true;
  try {
    const doc = JSON.parse(raw);
    if (!isObject(doc) || doc.schema !== 'bot-hot.v1') throw new Error('not a bot-hot.v1 document');
    out.joinPolicy = readJoinPolicy(doc.joinPolicy, 'joinPolicy', out.problems);
    out.join = bundleOf(doc.join, 'join', out.problems);
    out.capture = bundleOf(doc.capture, 'capture', out.problems);
    out.settings = readSettings(doc.settings, 'settings', false, out.problems, (name, text) => { env[name] = text; });
    for (const [code, given] of Object.entries(isObject(doc.settingsByLanguage) ? doc.settingsByLanguage : {})) {
      if (!LANGUAGE.test(code)) { out.problems.push(`settingsByLanguage.${code.slice(0, 20)}: not a language code`); continue; }
      const own: Record<string, string> = {};
      const read = readSettings(given, `settingsByLanguage.${code}`, true, out.problems, (name, text) => { own[name] = text; });
      if (Object.keys(own).length) { out.settingsByLanguage[code] = read; out.envByLanguage[code] = own; }
    }
  } catch (e) {
    out.problems.push(`VEXA_BOT_HOT_CONFIG: ${((e as Error)?.message ?? String(e)).slice(0, 200)}`);
  }
  log(`[bot-hot] settings ${JSON.stringify(out.settings)}${Object.keys(out.settingsByLanguage).length ? ` by language ${JSON.stringify(out.settingsByLanguage)}` : ''}${out.problems.length ? `; kept the image's value for: ${out.problems.join('; ')}` : ''}`);
  return out;
}

/** This process's hot configuration, applied as the module loads. */
export const hotLaunch: HotLaunch = applyHotConfig(process.env);
