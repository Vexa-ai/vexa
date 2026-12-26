/**
 * What a tape replay prints about its run: duplicated rows, who each row was attributed to, the readable
 * transcript, and agreement with the platform's own captions and with what the participants said.
 *
 * Each report reads the durable rows and writes to stdout or to a file. None of them changes the rows.
 */
import { readFileSync, writeFileSync } from 'node:fs';
import type { ChunkedTranscriber } from '../transcriber/index.js';
import { isUnattributed, type DurableRow, type DurableRows } from './durable-rows.js';
import type { Caption } from './tape-files.js';

/** A stretch of the meeting whose speaker the participants attested to. */
interface TruthWindow { label: string; t0: number; t1: number; who: string }

const percent = (part: number, whole: number): string => `${((part / whole) * 100).toFixed(1)}%`;
const count = <K>(tally: Map<K, number>, key: K): void => { tally.set(key, (tally.get(key) ?? 0) + 1); };
const total = (tally: Map<string, number>): number => [...tally.values()].reduce((a, b) => a + b, 0);
/** A segmentation id is no display name. */
const shownName = (speaker: string): string => /^seg_\d+$/.test(speaker) ? 'Speaker' : speaker;

/** DUPLICATION: a draft that became a second row for the same words shows up here. */
export function reportDuplication({ rows, writes, retracted }: DurableRows): void {
  const ids = [...rows.keys()];
  const kinds = new Map<string, Set<string>>();
  for (const id of ids) {
    const [, turn, draft] = /^turn:(\d+):(p?)\d+$/.exec(id) ?? [];
    if (turn !== undefined) kinds.set(turn, (kinds.get(turn) ?? new Set()).add(draft ? 'draft' : 'confirmed'));
  }
  console.log(`\nDUPLICATION`);
  console.log(`  publish calls (naive one-row-per-publish): ${writes.length}`);
  console.log(`  draft ids RETRACTED by the bot's pending reconcile : ${retracted}`);
  console.log(`  durable rows after UPSERT on segment_id  : ${rows.size}`);
  console.log(`  distinct texts among durable rows        : ${new Set([...rows.values()].map((row) => row.text)).size}`);
  console.log(`  durable rows carrying a DRAFT-ONLY id (:pN): ${ids.filter((id) => /:p\d+$/.test(id)).length}`);
  console.log(`  turns holding BOTH a draft id and a confirmed id: ${[...kinds.values()].filter((k) => k.has('draft')).length}`);
}

/** ATTRIBUTION: rows per name, and how the lane came to its names. */
export function reportAttribution(
  rows: DurableRows, lane: ReturnType<ChunkedTranscriber['stats']>,
  stt: { calls: number; failures: number } | null, spineChanges: { from: string; to: string; reason: string }[],
): void {
  const ordered = rows.byTime();
  const perName = new Map<string, number>();
  for (const row of ordered) count(perName, row.speaker);
  const { tracks } = lane;
  console.log(`\nATTRIBUTION`);
  console.log(`  label distribution: ${JSON.stringify(Object.fromEntries(perName))}`);
  console.log(`  renames issued: ${rows.renames}`);
  if (stt) console.log(`  REAL STT: ${stt.calls} call(s), ${stt.failures} failure(s)`);
  console.log(`  spine at end: ${lane.spine}; contested turns: ${lane.contested}; turns: ${lane.turns}; segments split by hint: ${lane.hintSplits}; fragments named by support: ${lane.fragmentsNamedBySupport}`);
  console.log(`  turn sources: ${JSON.stringify(lane.sources)}`);
  console.log(`  tracks: ${tracks.named}/${tracks.tracks} named — ${JSON.stringify(tracks.how)}`);
  console.log(`  track evidence: ${JSON.stringify(tracks.evidence)}; roster: ${JSON.stringify(tracks.roster)}`);
  console.log(`  roster refused: ${JSON.stringify(tracks.rosterPolluted)}; coverage: ${JSON.stringify(tracks.rosterCoverage)}`);
  console.log(`  orphan spans: ${lane.orphansContained}/${lane.orphans} contained by a single track (the rest were genuinely ambiguous)`);
  if (spineChanges.length) console.log(`  spine changes: ${spineChanges.map((e) => `${e.from}→${e.to}(${e.reason})`).join(', ')}`);
  const named = ordered.filter((row) => !isUnattributed(row.speaker)).length;
  console.log(`  rows carrying a HUMAN name: ${named}/${ordered.length} (${ordered.length ? percent(named, ordered.length) : '0%'})`);
}

/** The transcript as text, one line per surviving row. */
export function writeTranscript(rows: DurableRows, path: string): void {
  const ordered = rows.byTime();
  const clock = (ms: number): string => {
    const seconds = Math.max(0, Math.round((ms - ordered[0].startMs) / 1000));
    return [Math.floor(seconds / 60), seconds % 60].map((n) => String(n).padStart(2, '0')).join(':');
  };
  const lines = ordered.map((row) => `[${clock(row.startMs)}] ${shownName(row.speaker)}: ${row.text}`);
  writeFileSync(path, lines.join('\n') + '\n');
  console.log(`\nwrote ${lines.length} transcript line(s) → ${path}`);
}

/** Every publish call, drafts included: the only record of words that were shown and then withdrawn. */
export function writePublishCalls({ writes }: DurableRows, path: string): void {
  writeFileSync(path, writes.map((write) => JSON.stringify(write)).join('\n') + '\n');
  console.log(`wrote ${writes.length} publish call(s) → ${path}`);
}

/** The rows for a machine: what a durable store would be loaded with. */
export function writeRows(rows: DurableRows, path: string): void {
  const records = rows.byTime().map((row) => ({
    segment_id: row.id,
    start_epoch_s: row.startMs / 1000,
    end_epoch_s: row.endMs / 1000,
    speaker: shownName(row.speaker),
    text: row.text,
  }));
  writeFileSync(path, JSON.stringify(records, null, 2) + '\n');
  console.log(`wrote ${records.length} JSON row(s) → ${path}`);
}

/**
 * Agreement with the platform's captions. The captions favour whoever they hear best and are not
 * word-accurate, so this is agreement within a stated tolerance, not accuracy. `lagMs` is how far captions
 * trail the audio.
 */
export function reportCaptionAgreement(rows: DurableRows, captions: Caption[], lagMs: number, toleranceMs: number): void {
  console.log(`\nCAPTION ORACLE (${captions.length} caption(s), lag ${lagMs}ms, tolerance ±${toleranceMs}ms)`);
  if (captions.length === 0) {
    console.log('  no captions in this fixture — nothing to score against');
    return;
  }
  const ordered = rows.byTime();
  reportWordOverlap(ordered, captions);
  reportNameAgreement(ordered, captions, lagMs, toleranceMs);
}

/** How many of the captions' words we also have, whatever their order: the two transcripts are cut
 *  differently, so they cannot be aligned word by word. */
function reportWordOverlap(rows: DurableRow[], captions: Caption[]): void {
  // A caption grows in place: only the last form of each counts.
  const finals = captions.filter((caption, i) => !captions.slice(i + 1, i + 12)
    .some((later) => later.name === caption.name && later.text.startsWith(caption.text.slice(0, -1))));
  const theirs = wordCounts(finals);
  const ours = wordCounts(rows);
  let shared = 0;
  for (const [word, n] of theirs) shared += Math.min(n, ours.get(word) ?? 0);
  const recall = shared / (total(theirs) || 1);
  const precision = shared / (total(ours) || 1);
  const f1 = shared ? (2 * recall * precision) / (recall + precision) : 0;
  console.log(`  WORDS  oracle=${total(theirs)} ours=${total(ours)}  recall=${recall.toFixed(3)}  precision=${precision.toFixed(3)}  F1=${f1.toFixed(3)}`);
}

function wordCounts(texts: { text: string }[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const { text } of texts) for (const word of text.toLowerCase().match(/[a-z0-9'Ѐ-ӿ]+/g) ?? []) count(counts, word);
  return counts;
}

/** Each row against the author most captions within its span name. A row without a name is counted apart
 *  from a wrong one, and a row nobody captioned is not scored. */
function reportNameAgreement(rows: DurableRow[], captions: Caption[], lagMs: number, toleranceMs: number): void {
  let agree = 0, wrong = 0, unnamed = 0, unscored = 0;
  const confusion = new Map<string, number>();
  for (const { speaker, startMs, endMs } of rows) {
    const authors = new Map<string, number>();
    for (const { t, name } of captions) {
      if (t - lagMs >= startMs - toleranceMs && t - lagMs <= endMs + toleranceMs) count(authors, name);
    }
    if (authors.size === 0) { unscored++; continue; }
    const [[truth]] = [...authors].sort((a, b) => b[1] - a[1]);
    if (isUnattributed(speaker)) { unnamed++; count(confusion, `unnamed←${truth}`); }
    else if (speaker === truth) agree++;
    else { wrong++; count(confusion, `${speaker}←${truth}`); }
  }
  const named = agree + wrong;
  const scored = named + unnamed;
  console.log(`  ATTRIBUTION  scored=${scored} (of ${rows.length} rows; ${unscored} had no caption in span)`);
  console.log(`    named+agree      : ${agree}${named ? ` (${percent(agree, named)} of named)` : ''}`);
  console.log(`    named+WRONG      : ${wrong}`);
  console.log(`    unnamed          : ${unnamed}`);
  console.log(`    correct name DELIVERED: ${agree}/${scored}${scored ? ` (${percent(agree, scored)})` : ''}`);
  if (confusion.size) console.log(`    breakdown (ours←oracle): ${JSON.stringify(Object.fromEntries([...confusion].sort((a, b) => b[1] - a[1])))}`);
}

/** Rows against the windows whose speaker the participants attested to. */
export function reportGroundTruth(rows: DurableRows, path: string): void {
  const windows = JSON.parse(readFileSync(path, 'utf8')) as TruthWindow[];
  const ordered = rows.byTime();
  let right = 0, wrong = 0, unknown = 0;
  for (const { label, t0, t1, who } of windows) {
    const speakers = ordered.filter((row) => row.startMs >= t0 && row.startMs < t1).map((row) => row.speaker);
    const r = speakers.filter((speaker) => speaker === who).length;
    const u = speakers.filter((speaker) => speaker !== who && isUnattributed(speaker)).length;
    const w = speakers.length - r - u;
    right += r; wrong += w; unknown += u;
    console.log(`  ${label} (truth: ${who}) → right ${r} · wrong ${w} · unattributed ${u}`);
  }
  const named = right + wrong;
  console.log(`  TOTAL over ground truth: right ${right} · wrong ${wrong} · unattributed ${unknown}`
    + (named ? `  (accuracy over attributed: ${percent(right, named)})` : ''));
}
