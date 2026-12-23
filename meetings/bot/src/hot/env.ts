/**
 * The launch's hot configuration (bot-hot.v1), read before any other module of the bot.
 *
 * meeting-api may send `VEXA_BOT_HOT_CONFIG` beside the invocation. Its `settings` are applied HERE, by
 * setting the environment variable each setting stands for (hot/settings.bounds.json): the lanes read
 * those variables when their modules load, so this file must be the FIRST import of index.ts and must
 * import nothing from the bot or the @vexa lanes.
 *
 * It can never stop a bot: no variable, a malformed document or a value out of bounds leaves the
 * image's own value in place, and the report names what was dropped. This bot is the last check on
 * the bounds: a value the table marks `hot: false` is never taken from a launch. Only variables named in the table
 * can be set, so a document cannot reach any other part of the environment.
 *
 * `joinPolicy` is held the same way to the join module's own bounds table (join-policy.bounds.json of the
 * @vexa/join baked into the image, read as data, not imported): a field that is unknown, out of bounds or
 * marked `hot: false` is dropped and named, so a hot join bundle never receives a value the image would not
 * accept. Every joinPolicy the bot runs passes here, from the environment or from the start-time confirm.
 *
 * `settingsByLanguage` gives one language its own transcription window. The lanes take those values
 * (`envByLanguage`) when the meeting's language is known, so nothing of them goes into the environment.
 */
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export interface HotBundleSpec { version: string; sha256: string; url: string; signature: string; keyId: string; api: number }
export type HotValues = Record<string, Record<string, unknown>>;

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
  per_language?: boolean; hot?: boolean; min?: number; max?: number; values?: string[]; max_items?: number; item_min?: number; item_max?: number;
}

/** dist/ or src/ → the package root */
export const HOT_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'hot');

export function readSettingBounds(): Record<string, Record<string, SettingBound>> {
  return JSON.parse(readFileSync(join(HOT_DIR, 'settings.bounds.json'), 'utf8'));
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

export function settingOk(b: SettingBound, v: unknown): boolean {
  switch (b.type) {
    case 'number':
    case 'int':
      return typeof v === 'number' && Number.isFinite(v) && (b.type === 'number' || Number.isInteger(v))
        && v >= (b.min ?? -Infinity) && v <= (b.max ?? Infinity);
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

export interface JoinPolicyBound {
  type: 'int' | 'bool' | 'int_list'; default: unknown; hot?: boolean; reader?: string;
  min?: number; max?: number; each_max?: number; total_max?: number;
}

/** The baked @vexa/join's bounds table (platform → field → bound), read as a file beside its entry point. */
export function readJoinPolicyBounds(): Record<string, Record<string, JoinPolicyBound>> {
  const entry = createRequire(import.meta.url).resolve('@vexa/join');
  return JSON.parse(readFileSync(join(dirname(entry), 'join-policy.bounds.json'), 'utf8'));
}

function joinFieldOk(b: JoinPolicyBound, v: unknown, knocks: number): boolean {
  switch (b.type) {
    case 'bool':
      return typeof v === 'boolean';
    case 'int':
      return Number.isInteger(v) && (v as number) >= (b.min ?? -Infinity) && (v as number) <= (b.max ?? Infinity);
    case 'int_list': {
      if (!Array.isArray(v) || v.length > 20) return false;
      if (!v.every((n) => Number.isInteger(n) && n >= 0 && n <= (b.each_max ?? Infinity))) return false;
      if (b.total_max === undefined) return true;
      // the waits a whole knock sequence can spend (knocks-1 waits, the last value repeating)
      let total = 0;
      for (let k = 0; k < knocks - 1; k++) total += v.length ? v[Math.min(k, v.length - 1)] : 0;
      return total <= b.total_max;
    }
    default:
      return false;
  }
}

/**
 * Hold a launch's `joinPolicy` (platform → field → value) to the join bounds table: each accepted field is
 * kept, every other is named in `problems` and dropped (the join module then runs its default). Undefined
 * when nothing was given or nothing is kept. No table to read: the whole policy is dropped. Never throws.
 */
export function readJoinPolicy(
  given: unknown, where: string, problems: string[],
  bounds: () => Record<string, Record<string, JoinPolicyBound>> = readJoinPolicyBounds,
): HotValues | undefined {
  if (given === undefined || given === null) return undefined;
  if (!isObject(given)) { problems.push(`${where}: not an object`); return undefined; }
  let table: Record<string, Record<string, JoinPolicyBound>>;
  try { table = bounds(); } catch (e) {
    problems.push(`${where}: no join bounds to check it against (${((e as Error)?.message ?? String(e)).slice(0, 120)})`);
    return undefined;
  }
  const out: HotValues = {};
  for (const [platform, values] of Object.entries(given)) {
    const fields = Object.hasOwn(table, platform) ? table[platform] : undefined;
    if (!fields || !isObject(values)) { problems.push(`${where}.${platform}: unknown platform`); continue; }
    // ints before lists, so a list's total is checked against the knock count it runs with
    const names = Object.keys(values).sort((a, b) =>
      (Object.hasOwn(fields, a) && fields[a].type === 'int_list' ? 1 : 0) - (Object.hasOwn(fields, b) && fields[b].type === 'int_list' ? 1 : 0));
    for (const name of names) {
      const value = values[name];
      const b = Object.hasOwn(fields, name) ? fields[name] : undefined;
      if (!b) { problems.push(`${where}.${platform}.${name}: unknown field`); continue; }
      if (b.hot === false) { problems.push(`${where}.${platform}.${name}: set by the deployment, never by a launch`); continue; }
      const knocks = out[platform]?.maxKnocks ?? (Object.hasOwn(fields, 'maxKnocks') ? fields.maxKnocks.default : 1);
      if (!joinFieldOk(b, value, typeof knocks === 'number' ? knocks : 1)) {
        problems.push(`${where}.${platform}.${name}=${JSON.stringify(value)?.slice(0, 80)}: out of bounds`); continue;
      }
      (out[platform] ??= {})[name] = Array.isArray(value) ? [...value] : value;
    }
  }
  return Object.keys(out).length ? out : undefined;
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
