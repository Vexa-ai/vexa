/**
 * Replay a captured meeting tape through the real lane, offline, and print what it measured.
 *
 *   tsx src/replay/tape-replay.ts --tape <jsonl>
 *       [--turns <psv> | --turn-source pyannote|csrc|auto] [--grace-ms <n>]
 *       [--csrc <jsonl>] [--captions <jsonl>] [--no-captions] [--observations <jsonl>] [--roster "A,B"]
 *       [--hint-verdict [--hint-cut-lag-ms <n>]] [--self-name <name>]
 *       [--language <code>|auto] [--stt-url <url> [--stt-model <name>]] [--virtual-time | --realtime] [--verbose]
 *       [--gt <json>] [--cc-oracle [--cc-lag-ms <n>] [--cc-tol-ms <n>]]
 *       [--out <txt>] [--out-json <json>] [--out-writes <jsonl>]
 *
 * Where the turns come from is the thing under test:
 *
 *   --turns <psv>            the live run's own windows; only naming and publishing vary
 *   --turn-source pyannote   the real segmentation model over the tape's audio
 *   --turn-source csrc       the transport, from the tape's csrc file
 *   --turn-source auto       what production runs: pyannote until the transport speaks
 *
 * How time passes decides what the run can show. By default the tape is fed at once, so a turn is
 * transcribed in one pass: enough for naming and duplicates. --virtual-time runs the lane's heartbeat on the
 * tape's own clock, so passes come as they did live, in seconds. --realtime waits the real gaps.
 *
 * Files beside the tape (`.csrc.jsonl`, `.captions.jsonl`, `.observations.jsonl`) are found by name.
 * VEXA_STT_TOKEN carries the bearer token, never the command line. Without --stt-url the lane runs against a
 * stub that only exercises structure.
 */
import { ChunkedTranscriber, VirtualClock, type BoundaryEvent } from '../index.js';
import { flag, option } from './command-line.js';
import { DurableRows } from './durable-rows.js';
import {
  reportAttribution, reportCaptionAgreement, reportDuplication, reportGroundTruth, writePublishCalls, writeRows, writeTranscript,
} from './replay-report.js';
import { sttFor } from './stt.js';
import {
  loadCaptions, loadCsrc, loadRosterCoverage, loadRosterNames, loadTape, loadTurns, pcmOf, siblingSidecar,
} from './tape-files.js';

type TurnSourceArg = 'recorded' | 'pyannote' | 'csrc' | 'auto';
type Tape = ReturnType<typeof loadTape>;
type Inputs = ReturnType<typeof loadInputs>;
type SpineChange = { from: string; to: string; reason: string; tMs: number };
/** One thing that happened in the meeting, at its own time. */
interface TapeEvent { t: number; run: () => void }

const USAGE = 'usage: tsx src/replay/tape-replay.ts --tape <jsonl> [--turns <psv> | --turn-source pyannote|csrc|auto] [--csrc <jsonl>] [--captions <jsonl>] [--gt <json>] [--cc-oracle] [--hint-verdict [--hint-cut-lag-ms <n>]]';

async function main(): Promise<void> {
  const tapePath = option('tape');
  const turnsPath = option('turns');
  const turnSource = (option('turn-source') ?? (turnsPath ? 'recorded' : 'pyannote')) as TurnSourceArg;
  if (!tapePath || (turnSource === 'recorded' && !turnsPath)) {
    console.error(USAGE);
    process.exit(2);
  }

  const tape = loadTape(tapePath);
  const inputs = loadInputs(tapePath, turnSource);
  const wanted = option('language') ?? tape.language ?? 'auto';
  const language = wanted === 'auto' ? undefined : wanted;
  describe(tape, inputs, turnSource, language);

  const rows = new DurableRows();
  const spineChanges: SpineChange[] = [];
  const stt = sttFor({ url: option('stt-url'), model: option('stt-model'), language }, voiceWord);
  let cut: (ev: BoundaryEvent) => void = () => undefined;
  let lane: ChunkedTranscriber | undefined;
  /** Let the lane finish what it queued, a run of the segmentation model included, so that the next event
   *  finds it as it would have been live. */
  const drain = async (): Promise<void> => {
    for (let i = 0; i < 4; i++) await turnOfLoop();
    if (!lane) return;
    await lane.settled();
    await turnOfLoop();
  };
  const clock = flag('virtual-time') ? new VirtualClock({ startMs: firstMoment(tape, inputs), drain }) : null;

  lane = await ChunkedTranscriber.create({
    ...rows.sink(),
    ...(language ? { language } : {}),
    transcribe: stt.transcribe,
    ...(turnSource === 'recorded' ? { makeSegmenter: async (onBoundary) => {
      cut = onBoundary;
      return { appendFrame: async () => {}, reset: () => {} };
    } } : {}),
    ...(turnSource === 'csrc' || turnSource === 'auto' ? { turnSource } : {}),
    // Counted in audio, and a tape holds only the voiced part of a meeting: the default may be minutes here.
    ...(option('grace-ms') ? { turnSourceGraceMs: Number(option('grace-ms')) } : {}),
    ...(flag('hint-verdict') ? { hintIsVerdict: true } : {}),
    ...(option('hint-cut-lag-ms') ? { hintCutLagMs: Number(option('hint-cut-lag-ms')) } : {}),
    // The bot is in the roster too: this is the name it joins under.
    selfName: option('self-name') ?? 'Vexa',
    ...(clock ? { clock: { now: () => clock.now(), setHeartbeat: (fn, ms) => clock.setHeartbeat(fn, ms) } } : {}),
    onObservation: (change) => {
      spineChanges.push(change);
      console.log(`  [spine] ${change.from} → ${change.to} (${change.reason}) @${change.tMs}`);
    },
    log: (m) => { if (flag('verbose')) console.log(`  ${m}`); },
  });

  await play(timeline(lane, tape, inputs, (ev) => cut(ev)), clock, drain);
  await lane.dispose();

  reportDuplication(rows);
  reportAttribution(rows, lane.stats(), stt.real ? stt.used : null, spineChanges);
  const [out, outWrites, outJson, truth] = [option('out'), option('out-writes'), option('out-json'), option('gt')];
  if (out) writeTranscript(rows, out);
  if (outWrites) writePublishCalls(rows, outWrites);
  if (outJson) writeRows(rows, outJson);
  if (flag('cc-oracle')) {
    reportCaptionAgreement(rows, inputs.captions, Number(option('cc-lag-ms') ?? 1000), Number(option('cc-tol-ms') ?? 1000));
  }
  if (truth) reportGroundTruth(rows, truth);
}

/** The files beside the tape. A transport run without a csrc file is said aloud: its empty transcript would
 *  otherwise look like a broken lane. */
function loadInputs(tapePath: string, turnSource: TurnSourceArg) {
  const onTransport = turnSource === 'csrc' || turnSource === 'auto';
  const csrcPath = option('csrc') ?? (onTransport ? siblingSidecar(tapePath, 'csrc') : null);
  const transport = csrcPath ? loadCsrc(csrcPath) : [];
  if (onTransport && transport.length === 0) {
    console.error(`WARNING: --turn-source ${turnSource} but no transport transitions were found`
      + `${csrcPath ? ` in ${csrcPath}` : ' (no csrc sidecar beside the tape)'}`
      + (turnSource === 'csrc' ? ' — this run will produce nothing.' : ' — this run will stay on pyannote.'));
  }
  const observations = option('observations') ?? siblingSidecar(tapePath, 'observations');
  const captions = option('captions') ?? siblingSidecar(tapePath, 'captions');
  return {
    turns: turnSource === 'recorded' ? loadTurns(option('turns')!) : [],
    transport,
    captions: captions ? loadCaptions(captions) : [],
    /** --no-captions: they no longer help to name anyone, but are still there to compare with. */
    captionsAsEvidence: !flag('no-captions'),
    rosterNames: observations ? loadRosterNames(observations) : [],
    rosterCoverage: observations ? loadRosterCoverage(observations) : [],
    /** --roster: names the operator gives for a tape that recorded none. */
    rosterSupplied: (option('roster') ?? '').split(',').map((name) => name.trim()).filter(Boolean),
  };
}

function describe(tape: Tape, inputs: Inputs, turnSource: TurnSourceArg, language: string | undefined): void {
  const { transport, captions, rosterNames, rosterCoverage, rosterSupplied } = inputs;
  console.log(`tape: ${tape.frames.length} audio frame(s), ${tape.hints.length} hint(s), ${transport.length} transport transition(s), ${captions.length} caption(s)`);
  if (rosterNames.length) console.log(`roster: ${rosterNames.length} observed sighting(s) from the tape`);
  if (rosterCoverage.length) console.log(`roster coverage: ${JSON.stringify(rosterCoverage.map((c) => `${c.named}/${c.participants}`))}`);
  if (rosterSupplied.length) console.log(`roster: ${JSON.stringify(rosterSupplied)} SUPPLIED BY --roster (not observed in the meeting)`);
  console.log(`language: ${language ?? 'auto (whisper decides, as the live bot did)'}`);
  if (!inputs.captionsAsEvidence) console.log(`captions: WITHHELD as name evidence (--no-captions); still used as the scoring oracle`);
  console.log(`turn source: ${turnSource}${turnSource === 'recorded' ? ` (${inputs.turns.length} live window(s))` : ''}`);
}

/** Everything the tape recorded, in time order, as calls on the lane. Recorded turns go to `cut`. */
function timeline(
  lane: ChunkedTranscriber, { frames, hints }: Tape, inputs: Inputs, cut: (ev: BoundaryEvent) => void,
): TapeEvent[] {
  const events: TapeEvent[] = [
    ...frames.map((f) => ({ t: f.ts, run: () => lane.feedAudio(pcmOf(f), f.ts) })),
    ...hints.map((h) => ({ t: h.t, run: () => lane.recordHint(h.name, 'dom-outline', h.t, h.isEnd) })),
    ...inputs.turns.flatMap(({ t0, t1 }) => [
      { t: t0, run: () => cut({ tMs: t0, kind: 'silence→speaker', confidence: 0.9 }) },
      { t: t1, run: () => cut({ tMs: t1, kind: 'speaker→silence', confidence: 0.9 }) },
    ]),
    ...inputs.transport.map((ev) => ({ t: ev.tMs, run: () => lane.recordTransportEvent(ev) })),
    // Only settled captions: the author of another may still change.
    ...inputs.captions.filter((c) => inputs.captionsAsEvidence && c.stable)
      .map((c) => ({ t: c.t, run: () => lane.recordCaption(c.name, c.t) })),
    ...inputs.rosterNames.map((r) => ({ t: r.tMs, run: () => lane.recordRosterName(r.name, r.tMs) })),
    ...inputs.rosterCoverage.map((c) => ({ t: c.tMs, run: () => lane.recordRosterCoverage(c.named, c.participants, c.tMs) })),
  ];
  // Supplied names are seen three times from the start on, like a roster that is read every few seconds.
  for (const i of frames.length ? [0, 5, 10] : []) {
    const at = frames[Math.min(i, frames.length - 1)].ts;
    for (const name of inputs.rosterSupplied) events.push({ t: at, run: () => lane.recordRosterName(name, at) });
  }
  return events.sort((a, b) => a.t - b.t);
}

/** Run the events in order: on the lane's virtual clock, at the real pace, or at once. */
async function play(events: TapeEvent[], clock: VirtualClock | null, drain: () => Promise<void>): Promise<void> {
  const startedAt = Date.now();
  for (const [i, { t, run }] of events.entries()) {
    if (flag('realtime')) {
      const wait = startedAt + (t - events[0].t) - Date.now();
      if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
    } else if (clock) {
      await clock.advanceTo(t);
    }
    run();
    if (clock) await drain();
    else if (!flag('realtime') && i % 200 === 0) await turnOfLoop();
  }
  if (!clock) return;
  // The last turn is finished by the heartbeat, some time after the tape ends.
  await clock.advanceTo(events.length ? events[events.length - 1].t + 30_000 : clock.now());
  console.log(`virtual time: ${clock.heartbeatsFired()} heartbeat(s) fired, ${clock.advancedMs()}ms of lane clock advanced, across the tape`);
}

const turnOfLoop = (): Promise<unknown> => new Promise((resolve) => setImmediate(resolve));

function firstMoment({ frames, hints }: Tape, { transport }: Inputs): number {
  const first = Math.min(frames[0]?.ts ?? Infinity, hints[0]?.t ?? Infinity, transport[0]?.tMs ?? Infinity);
  return Number.isFinite(first) ? first : Date.now();
}

/**
 * The stub's word for one second of a window: made of the window's loudness and first samples. A turn that
 * is sent again as it grows then opens with the same words, which lets them confirm, and another turn has
 * other words, which the lane would else drop as an echo of its prompt.
 */
function voiceWord(pcm: Float32Array, second: number): string {
  const energy = pcm.reduce((sum, x) => sum + x * x, 0);
  const loudness = Math.round(Math.sqrt(energy / Math.max(1, pcm.length)) * 100);
  const opening = pcm.subarray(0, 64).reduce((hash, x) => (hash * 31 + Math.round(x * 1000)) | 0, 0);
  return `v${loudness}s${Math.abs(opening % 9973)}w${second}`;
}

void main().catch((e) => { console.error('tape-replay failed:', e); process.exit(1); });
