/**
 * Holds a launch's join policy to the join module's own bounds (join-policy.bounds.json of the @vexa/join in
 * the image, read as data, not imported): a field that is unknown, out of bounds or marked `hot: false` is
 * dropped and named, so a hot join bundle never receives a value the image would not accept. Every join policy
 * the bot runs passes here, from the environment or from the start-time confirm.
 */
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { isObject, type HotValues } from './types.js';

export interface JoinPolicyBound {
  type: 'int' | 'bool' | 'int_list'; default: unknown; hot?: boolean; reader?: string;
  min?: number; max?: number; each_max?: number; total_max?: number; under?: string;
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
 * kept, every other is named in `problems` and dropped (the join module then runs its default). A field that
 * must stay under another and does not is dropped together with it. Undefined when nothing was given or
 * nothing is kept. No table to read: the whole policy is dropped. Never throws.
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
    const kept = out[platform] ?? {};
    for (const [name, value] of Object.entries(kept)) {
      const { under, default: usual } = fields[name];
      if (!under || value === usual) continue;
      const limit = kept[under] ?? fields[under].default;
      if ((value as number) < (limit as number)) continue;
      problems.push(`${where}.${platform}.${name}=${value}: not under ${under}=${limit}, both dropped`);
      delete kept[name]; delete kept[under];
    }
    if (!Object.keys(kept).length) delete out[platform];
  }
  return Object.keys(out).length ? out : undefined;
}
