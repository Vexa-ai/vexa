/**
 * Names the rule that condemns a piece of text speech-to-text invented, or says to publish it.
 *
 * Invented text arrives with healthy confidence and real energy (the non-speech is often music),
 * so only the string identifies it. The phrase list is this lane's own, `hallucinations/mixed.txt`:
 * it holds only media artifacts, never short replies such as "Yeah." that people really say.
 *
 * The per-channel lane has the same matching rules; the two modules may not import each other, so
 * they are stated here again.
 *
 * Off switch: VEXA_MIXED_HALLUCINATION_GATE=off.
 */

import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export type HallucinationRule =
  | 'phrase'       // the whole text is a listed phrase, exactly or with punctuation ignored
  | 'pattern'      // a listed pattern matches
  | 'repetition';  // the text opens with one short unit said over and over

export interface SuppressedSegment {
  text: string;
  startMs: number;
  endMs: number;
  rule: HallucinationRule;
}

const UNIT_LENGTHS = [3, 4, 5, 6];
/** Times a unit must be said to count as a loop. Env: VEXA_REPEAT_LOOP_MIN, which the per-channel lane reads too. */
const MIN_REPEATS = Number((typeof process !== 'undefined' && process.env?.VEXA_REPEAT_LOOP_MIN) || 3);

let lists: Set<string> | null = null;
let patterns: RegExp[] = [];

/** Which rule condemns this text, or null to publish it. There is no "single short word" rule:
 *  it would remove a real meeting's "Yep." and "Right.". */
export function hallucinationRule(text: string): HallucinationRule | null {
  if (typeof process !== 'undefined' && process.env?.VEXA_MIXED_HALLUCINATION_GATE === 'off') return null;
  const trimmed = (text ?? '').trim();
  if (!trimmed) return null;
  const phrases = load();
  const lower = trimmed.toLowerCase();
  const bare = lower.replace(/[.!?…]+$/, '');
  if (phrases.has(lower)) return 'phrase';
  if (bare !== lower && [bare, `${bare}.`, `${bare}...`].some((form) => phrases.has(form))) return 'phrase';
  if (patterns.some((pattern) => pattern.test(trimmed))) return 'pattern';
  return repetitionLoop(trimmed) ? 'repetition' : null;
}

/** The same for a growing window: repetition condemns the window only when the repeated prefix
 *  is at least 80% of the whole result, so one stutter at the start does not cost the sentence. */
export function teamsWindowHallucinationRule(text: string): HallucinationRule | null {
  const rule = hallucinationRule(text);
  if (rule !== 'repetition') return rule;
  const words = text.trim().split(/\s+/);
  for (const unit of UNIT_LENGTHS) {
    const said = unitsOf(words, unit);
    const others = said.findIndex((phrase) => phrase !== said[0]);
    const repeats = others < 0 ? said.length : others;
    if (repeats >= MIN_REPEATS && (repeats * unit) / words.length >= 0.8) return 'repetition';
  }
  return null;
}

/** Forget the loaded lists, so a test can point the loader at another folder. */
export function resetHallucinationCache(): void { lists = null; patterns = []; }

/** The phrases of every list beside this module (`hallucinations/`, copied into `dist/`), read once. A
 *  list that cannot be read, or a pattern that does not parse, is skipped: the gate never fails a turn. */
function load(): Set<string> {
  if (lists) return lists;
  lists = new Set();
  const dir = resolve(dirname(fileURLToPath(import.meta.url)), './hallucinations');
  try {
    for (const file of existsSync(dir) ? readdirSync(dir) : []) {
      if (!file.endsWith('.txt')) continue;
      for (const line of readFileSync(join(dir, file), 'utf-8').split('\n').map((l) => l.trim())) {
        if (!line || line.startsWith('#')) continue;
        if (!line.startsWith('re:')) lists.add(line.toLowerCase());
        else try { patterns.push(new RegExp(line.slice(3), 'i')); } catch { /* skip this pattern */ }
      }
    }
  } catch { /* no list, no gate */ }
  for (const phrase of extraPhrases()) lists.add(phrase);
  return lists;
}

/** VEXA_HALLUCINATION_EXTRA: a JSON list of further exact phrases to drop. */
function extraPhrases(): string[] {
  try {
    const list = JSON.parse((typeof process !== 'undefined' && process.env?.VEXA_HALLUCINATION_EXTRA) || '[]');
    return Array.isArray(list) ? list.filter((p) => typeof p === 'string' && p.trim()).map((p: string) => p.trim().toLowerCase()) : [];
  } catch {
    return [];
  }
}

/** Does the text open with a unit of 3 to 6 words that it says MIN_REPEATS times or more? */
function repetitionLoop(text: string): boolean {
  const words = text.split(/\s+/);
  return UNIT_LENGTHS.some((unit) => {
    const said = unitsOf(words, unit);
    return said.filter((phrase) => phrase === said[0]).length >= MIN_REPEATS;
  });
}

/** The words in groups of `unit`, lower case; a rest shorter than that is left out. */
function unitsOf(words: string[], unit: number): string[] {
  return Array.from({ length: Math.floor(words.length / unit) }, (_, i) =>
    words.slice(i * unit, (i + 1) * unit).join(' ').toLowerCase());
}
