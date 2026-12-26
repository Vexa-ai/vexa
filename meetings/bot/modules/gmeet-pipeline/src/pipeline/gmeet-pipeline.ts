/**
 * gmeet-pipeline — Google Meet CHANNEL-routed strategy (overlap-safe).
 *
 *   capture.v1 (audio frames: CHANNEL index + glow NAME bound at the source)
 *        ──►  transcript.v1 (named segments + live drafts)
 *
 * Google Meet delivers
 * each active speaker on a SEPARATE channel, so audio is routed by CHANNEL: two
 * speakers talking at once land on separate per-channel streams and are
 * transcribed INDEPENDENTLY — no muddling, onsets intact. The glow names each
 * channel-TURN, bound at the turn's ONSET (a single tile lit, before any overlap)
 * and HELD through the overlap (where per-frame glow would be ambiguous → UNKNOWN).
 *
 * Each (channel, turn) is its OWN SpeakerStreamManager stream with a name FIXED at
 * onset (`ch-<n>:<turn>`). A turn ends on a silence gap OR a confident glow-name
 * CHANGE (overlap rotates a channel mid-stream with no gap), opening a fresh turn —
 * so a stream's name never relabels mid-flight — no async flush/relabel race.
 *
 * CONTRACT BOUNDARY: identity is CARRIED (the glow bound it at capture), never
 * derived. No diarizer, no post-hoc window-match.
 */
import { SpeakerStreamManager, type CoverageStats, type LaneLevels, type MissingRange, type ProgressStats, type SpeakerStreamManagerConfig, type SttPressureView } from '../speaker-streams/manager.js';
import { log } from '../log.js';
import { isHallucination } from '../hallucinations/filter.js';
import { quietVoiceSegments, type TranscriptionResult } from '@vexa/transcribe-whisper';
import { readOn } from './read-on.js';
import type { TranscriptSegment, TranscriptSink } from '../contracts/transcript-v1.js';

/** A reconfirmation that leaves out this many consecutive words of its drafts, with little or nothing in
 *  their place, is checked for audio it did not read (`readOn`). 0 uses every answer. Env: VEXA_RECONFIRM_LOST_WORDS. */
const RECONFIRM_LOST_WORDS = Number((typeof process !== 'undefined' && process.env?.VEXA_RECONFIRM_LOST_WORDS) || 4);

interface RequestHint { language?: string; quietVoiceOnly?: boolean; wanted?: () => boolean }

export interface GmeetPipelineOptions {
  /** One Whisper round-trip (transcription.v1). language is baked into the closure by the host. A request
   *  marked `quietVoiceOnly` must reach the STT client marked: it judges that answer (TranscribeOptions). One whose
   *  `wanted` says no must not be sent any more. */
  transcribe: (pcm: Float32Array, prompt?: string, hint?: RequestHint) => Promise<TranscriptionResult>;
  /** Pin a speaker's language once two consecutive answers of 3+ words agree on it (and the STT, when
   *  it reports one, is ≥0.7 sure): later requests for that speaker carry it as a hint instead of
   *  re-detecting per window — re-detection on a quiet stretch is where invented languages come from.
   *  The host decides whether a hint is honoured (auto mode). Default true. */
  pinLanguage?: boolean;
  /** How often (ms) a pinned language is put to the test: one window of the speaker goes out without
   *  the pin. A sure answer in another language is used as it is, and a second one from different audio
   *  moves the pin; an unsure one is asked again with the pin, so a check costs at most one request
   *  more. Without it a speaker who changes language stays pinned to the first language. The next
   *  person on a reused browser channel has a pin of their own when the turn is named; a turn with no
   *  name starts without one. 0 or absent: a pin never moves. */
  languageRecheckMs?: number;
  /** Where transcript.v1 segments + drafts land (consumer = collector/rendering). */
  sink: TranscriptSink;
  /** Named attribution source. Null omits browser provenance for native identities. */
  speakerSource?: 'glow-bound' | null;
  /** Host-provided channel identity; defaults to the browser channel key. */
  channelKey?: (channel: number) => string;
  /** Label for a turn whose onset had no single confident glow. Default 'Speaker'. */
  unknownLabel?: string;
  /** SpeakerStreamManager tuning (turn gating / confirmation). */
  config?: SpeakerStreamManagerConfig;
  /** The STT client's back-pressure (its shared gate). Default: the `sttPressure` the transcribe
   *  function carries, if any. While it backs off the lane sends no duplicates or pipelined drafts. */
  sttPressure?: SttPressureView;
  /** Silence gap (ms) on a channel that ends its turn (→ re-bind on the next onset). Default 1000. */
  onsetGapMs?: number;
  /** Surface a transcribe FAILURE (P18: fail loud + attributable). The pipeline still
   *  degrades gracefully (empty turn) so it doesn't wedge, but it reports the fault here
   *  so the host can make it observable (a /ws health frame, telemetry, lifecycle) instead
   *  of a silent "no transcript". Receives the thrown value (e.g. a TranscriptionError). */
  onError?: (fault: unknown) => void;
  /** A closed turn is freed once it owes nothing (its last request answered); this bounds how long
   *  it may wait for a slow STT. Past it the turn is removed and its untranscribed audio is counted
   *  as dropped, loudly. Default 600000 (10 min — beyond the client's worst case of four timed-out
   *  attempts on a deferred final). */
  closeSettleCapMs?: number;
  /** Interval of the per-meeting `[COVERAGE]` log line (ms). 0 disables the periodic line; the
   *  line is always written once at dispose. Default 60000. */
  coverageLogIntervalMs?: number;
  /** How far transcription is behind capture, reported every `progressIntervalMs` while it changes
   *  and once at dispose — so a UI can tell a quiet speaker ("no words") from a slow STT ("behind"). */
  onProgress?: (p: TranscriptionProgress) => void;
  /** Interval of `onProgress` (ms). Default 5000. */
  progressIntervalMs?: number;
  /** The final pass: on dispose, every window still owed a transcript (one that failed and is waiting
   *  for its retry, or still in flight) is retried until it lands or this much time has passed (ms).
   *  Only then is the lane complete; what is left is logged as [AUDIO-UNTRANSCRIBED] with its time
   *  range and counted as dropped. Default 120000. */
  finalPassMs?: number;
  /** SHOW FAST, THEN RECONFIRM. When > 0, every window the lane confirms goes out at once as a DRAFT
   *  (completed:false), and the speaker's drafts are grouped: when the speaker pauses for
   *  `reconfirmIdleMs`, or the group spans this many seconds, the group's audio is transcribed again
   *  in one request, with the speaker's earlier text as context, and ONE confirmed segment replaces
   *  the drafts (under the first draft's id; the other draft ids are withdrawn). The request goes
   *  through the same transcribe (so the bot's shared STT gate counts it) and waits while that gate
   *  backs off. An answer that leaves out words the drafts hold (VEXA_RECONFIRM_LOST_WORDS, default 4 in
   *  a row) is read on where it has no words for a voice (`readOn`). Past `reconfirmHoldMs`, or if the
   *  request fails, comes back empty or words are still missing, the drafts are confirmed as they are —
   *  reconfirmation may lag under overload, it never loses words. 0 disables (the lane's confirmed
   *  windows are published as they are). Default 0. */
  reconfirmSec?: number;
  /** Pause (ms) after a speaker's last draft that closes the group. Default 1500. */
  reconfirmIdleMs?: number;
  /** How long a group may wait for STT back-pressure to clear before its drafts are confirmed as
   *  they are (ms). Default 15000. */
  reconfirmHoldMs?: number;
}

/** The lane's progress report (snake_case: it goes on the wire as is). */
export interface TranscriptionProgress {
  /** Seconds of captured audio not yet transcribed or otherwise resolved. */
  backlog_s: number;
  /** Seconds since the last voiced frame; null before any. */
  silence_s: number | null;
  captured_s: number;
  transcribed_s: number;
}

export interface GmeetPipeline {
  /** One capture.v1 frame: CHANNEL index + glow NAME (undefined ⇒ no single glow now). */
  feedAudio(channel: number, glowName: string | undefined, pcm: Float32Array, tsMs: number): void;
  /** Throw away what is held of a channel, as its speaker asked: sound not transcribed yet, drafts and answers on
   *  their way. Drafts already shown are withdrawn. The channel's next frame starts afresh. */
  forget(channel: number): void;
  flush(): Promise<void>;
  dispose(): Promise<void>;
  /** Seconds of audio captured / submitted / transcribed / skipped / dropped so far. */
  coverage(): CoverageStats;
  /** Seconds behind / seconds silent, now. */
  progress(): ProgressStats;
  /** Captured audio that will never be transcribed, by capture time (empty when nothing was lost). */
  missingRanges(): MissingRange[];
  /** Per speaker lane, named `ch-<channel>` by its capture channel: how loud its frames at or above the
   *  silence level were, and the seconds cut as over silence. Numbers only. */
  laneLevels(): LaneLevels[];
  /** STOP BUDGET: the host will not wait any longer — every window still owed is recorded as
   *  missing now (the lane's own close accounting), so the terminal report can carry it. */
  abandon(): void;
}

/** One log line for a meeting's coverage: what was captured, what reached STT, where it ended up. */
export function formatCoverage(c: CoverageStats): string {
  const pct = c.capturedSec > 0 ? Math.round((c.transcribedSec / c.capturedSec) * 100) : 0;
  return `[COVERAGE] captured=${c.capturedSec}s submitted=${c.submittedSec}s transcribed=${c.transcribedSec}s ` +
    `(${pct}% of captured) no_speech=${c.noSpeechSec}s short=${c.shortSec}s dropped=${c.droppedSec}s over_silence=${c.overSilenceSec}s ` +
    `active_rms_p50=${c.activeRmsP50} active_rms_p10=${c.activeRmsP10} loudest=${c.loudestRms} loudest_skipped=${c.loudestSkippedRms}`;
}

export function createGmeetPipeline(opts: GmeetPipelineOptions): GmeetPipeline {
  const UNKNOWN = opts.unknownLabel ?? 'Speaker';
  const ONSET_GAP = opts.onsetGapMs ?? 1000;
  const sttPressure = opts.sttPressure ?? (opts.transcribe as { sttPressure?: SttPressureView }).sttPressure;
  const mgr = new SpeakerStreamManager(sttPressure && !opts.config?.sttPressure ? { ...opts.config, sttPressure } : opts.config);
  const inflight = new Set<Promise<void>>();
  // Per channel: the CURRENT turn's stream key, bound name, last-audio time, turn counter.
  const chan = new Map<number, { key: string; name: string; lastMs: number; turn: number }>();
  /** Each channel's lane key (`channelKey`, which may be a participant's identity) to its channel number. */
  const channelOfLane = new Map<string, number>();

  const channelOf = (key: string) => key.replace(/#\d+$/, '').replace(/:\d+$/, '');
  /** Per channel key, the last turn whose sound and words were thrown away (`forget`). */
  const forgottenTo = new Map<string, number>();
  const forgotten = (key: string): boolean =>
    Number(/:(\d+)(?:#\d+)?$/.exec(key)?.[1] ?? 0) <= (forgottenTo.get(channelOf(key)) ?? -1);
  /** Every request and every segment of the lane passes here, so nothing of a forgotten turn leaves it. */
  const nothing: TranscriptionResult = { text: '', language: '', duration: 0, segments: [] };
  const transcribe = async (key: string, pcm: Float32Array, prompt?: string, hint?: RequestHint): Promise<TranscriptionResult> => {
    if (forgotten(key)) return nothing;
    const answer = await opts.transcribe(pcm, prompt, { ...hint, wanted: () => !forgotten(key) });
    return forgotten(key) ? nothing : answer;
  };
  const shownDrafts = new Map<string, TranscriptSegment>();
  const pass = (seg: TranscriptSegment, to: (seg: TranscriptSegment) => void): void => {
    if (forgotten(seg.speaker_key ?? '')) return;
    if (!seg.completed && seg.text) shownDrafts.set(seg.segment_id, seg); else shownDrafts.delete(seg.segment_id);
    to(seg);
  };
  const sink: TranscriptSink = {
    segment: (seg) => pass(seg, (s) => opts.sink.segment(s)),
    ...(opts.sink.draft ? { draft: (seg: TranscriptSegment) => pass(seg, (s) => opts.sink.draft!(s)) } : {}),
    finalize: () => opts.sink.finalize(),
  };

  // Emit the SEALED transcript.v1 shape (snake_case, segment_id + completed, source
  // in the contract's enum) — the pipeline IS the transcript.v1 producer, so its
  // output conforms to meetings/shared/contracts/transcript.v1 (pinned by the replay golden).
  const segOf = (speakerName: string, key: string, text: string, startMs: number, endMs: number, completed: boolean, lang?: string): TranscriptSegment => {
    const named = speakerName !== UNKNOWN;
    return {
      segment_id: `${key}:${Math.round(startMs)}`,
      speaker: speakerName, speaker_key: key, text,
      start: startMs / 1000, end: endMs / 1000, completed, words: [],
      language: lang ?? null,
      ...(!named ? {source: 'provisional-cluster-id' as const}
        : opts.speakerSource === null ? {} : {source: opts.speakerSource ?? 'glow-bound' as const}),
      confidence: named ? 1 : 0,
    };
  };

  // The window's language off the transcription.v1 result: the per-call detection in auto mode, or the
  // invocation-forced code (baked into the transcribe closure, echoed back by the service).
  // 'unknown' is the client's no-detection sentinel, not an ISO code — NULL stays honest.
  const langOf = (l: string | undefined): string | undefined =>
    l && l !== 'unknown' ? l : undefined;
  /** A pin goes back to the service as the request's language, which takes a code, with a region or without
   *  ("en", "pt-BR"): a language reported by any other name is never pinned. */
  const canPin = (lang: string): boolean => /^[a-z]{2,3}([-_][a-z\d]{2,8})*$/i.test(lang);

  // Each request carries its number back, so several requests for one speaker (a stalled one and the
  // window sent again beside it) are told apart and only the newest valid answer is used.
  // Per voice (`voiceOf`): the pinned language, or the streak towards one.
  type ChannelLanguage = {
    pinned?: string; last?: string; streak: number;
    /** When the pin was set or last tested. */
    checkedAt?: number;
    /** Set while a sure answer spoke against the pin: requests go out without it until this settles. */
    doubt?: { lang: string; key: string; samples: number; asked: number };
  };
  const langs = new Map<string, ChannelLanguage>();
  /** Per stream key, the name its turn is bound to. */
  const chanName = new Map<string, string>();
  const streamOf = (key: string) => key.replace(/#\d+$/, '');
  /** Whose words a stream carries. A host's own channel identity (`channelKey`) is one person already. A
   *  browser channel is handed from one person to the next: there it is the turn's bound name on that
   *  channel, or the stream itself while the turn has none. Its language and reconfirmation context are
   *  that voice's; a name misbound on one channel touches no other. */
  const voiceOf = (key: string): string => {
    if (opts.channelKey) return JSON.stringify(['channel', channelOf(key)]);
    const name = chanName.get(streamOf(key));
    return name && name !== UNKNOWN ? JSON.stringify(['name', channelOf(key), name]) : JSON.stringify(['stream', streamOf(key)]);
  };
  /** The pin a request carries: none while the pin is in doubt. */
  const pinOf = (key: string): { language: string } | undefined => {
    const st = langs.get(voiceOf(key));
    return st?.pinned && !st.doubt ? { language: st.pinned } : undefined;
  };
  const RECHECK_MS = Math.max(0, opts.languageRecheckMs ?? 0);
  const RECHECK_MIN_SAMPLES = 16_000;      // under a second of audio is too little to detect from
  const RECHECK_MIN_PROB = 0.8;
  let asked = 0;                           // the order the test windows went out in: answers can come back in another
  /** One live window through the STT, testing the pin when it is due. Every request for a quiet voice is
   *  marked and its answer judged; a quiet voice never moves the pin nor settles a doubt about it. */
  const transcribeWindow = async (key: string, pcm: Float32Array, prompt: string | undefined, quiet: boolean): Promise<TranscriptionResult | undefined> => {
    const send = async (pin: { language: string } | undefined) =>
      judged(await transcribe(key, pcm, prompt, quiet ? { ...pin, quietVoiceOnly: true } : pin), quiet, pcm.length / 16_000);
    const st = langs.get(voiceOf(key));
    const due = RECHECK_MS > 0 && !!st?.pinned && pcm.length >= RECHECK_MIN_SAMPLES
      && (!!st.doubt || Date.now() - (st.checkedAt ?? 0) >= RECHECK_MS);
    if (!st || !due) return send(pinOf(key));
    if (!quiet) st.checkedAt = Date.now();
    const mine = ++asked;
    const r = await send(undefined);
    const lang = langOf(r?.language);
    if (lang === st.pinned) { if (!quiet) st.doubt = undefined; return r; }
    const words = (r?.text || '').trim().split(/\s+/).filter(Boolean).length;
    const prob = r?.language_probability || 1;   // absent or 0: this STT reports none
    if (!lang || words < 3 || prob < RECHECK_MIN_PROB) {
      if (!quiet) st.doubt = undefined;
      return send({ language: st.pinned! });
    }
    if (quiet) return r;
    const seen = st.doubt;
    if (seen?.lang !== lang) {
      st.doubt = { lang, key, samples: pcm.length, asked: mine };
    } else if (seen.key === key && mine < seen.asked) {
      // An earlier, shorter window of the same audio, answered late: nothing new.
    } else if (seen.key !== key || pcm.length < seen.samples) {
      // Another turn, or a window whose front has moved on: not the same audio sent again.
      log(`[gmeet-pipeline] language pin moved for ${channelOf(key)}: ${st.pinned} → ${canPin(lang) ? lang : 'none'}`);
      st.pinned = canPin(lang) ? lang : undefined; st.streak = 0; st.doubt = undefined;
    } else {
      seen.samples = pcm.length; seen.asked = mine;
    }
    return r;
  };
  const observeLanguage = (key: string, r: TranscriptionResult | undefined) => {
    if (opts.pinLanguage === false || !r) return;
    const lang = langOf(r.language);
    const words = (r.text || '').trim().split(/\s+/).filter(Boolean).length;
    if (!lang || !canPin(lang) || words < 3 || (r.language_probability !== undefined && r.language_probability > 0 && r.language_probability < 0.7)) return;
    const st = langs.get(voiceOf(key)) ?? { streak: 0 };
    if (st.pinned) return;
    st.streak = st.last === lang ? st.streak + 1 : 1;
    st.last = lang;
    if (st.streak >= 2) { st.pinned = lang; st.checkedAt = Date.now(); log(`[gmeet-pipeline] language pinned for ${channelOf(key)}: ${lang}`); }
    langs.set(voiceOf(key), st);
  };
  /** The answer to a request sent only for a quiet voice, as the STT client judges it (TranscribeOptions),
   *  judged here again: only segments that lie in the audio, hold words and carry a good score, none
   *  ending past the audio sent, and text made of them alone, whatever `transcribe` did with the mark.
   *  Every other answer is used as it is. */
  const judged = (r: TranscriptionResult | undefined, quiet: boolean, audioSec: number): TranscriptionResult | undefined => {
    if (!quiet || !r) return r;
    const segments = quietVoiceSegments(r.segments ?? [], audioSec);
    return { ...r, segments, text: segments.map((s) => (s.text || '').trim()).filter(Boolean).join(' ') };
  };
  mgr.onSegmentReady = (speakerId, _name, audio, requestId, quiet) => {
    const p = (async () => {
      try {
        const r = await transcribeWindow(speakerId, audio, mgr.getLastConfirmedText(speakerId) || undefined, quiet);
        observeLanguage(speakerId, r);
        const segs = r?.segments, text = (r?.text || '').trim();
        // A quiet window none of whose text was kept says nothing about the language either.
        const lang = quiet && !text ? undefined : langOf(r?.language);
        if (r?.overSilence?.length) mgr.noteOverSilence(speakerId, requestId, r.overSilence, !!text);
        mgr.handleTranscriptionResult(speakerId, text, segs?.[segs.length - 1]?.end, segs, lang, requestId);
      } catch (e) {
        opts.onError?.(e);                          // P18: report the fault, don't swallow it…
        mgr.handleTranscriptionFault(speakerId, e, requestId);  // …a draft keeps its audio; a final counts its loss
      }
    })();
    inflight.add(p);
    void p.finally(() => inflight.delete(p));
  };

  // ── show fast, then reconfirm ───────────────────────────────────────────────────────────────────
  const RECONFIRM_MS = Math.max(0, (opts.reconfirmSec ?? 0) * 1000);
  const RECONFIRM_IDLE = opts.reconfirmIdleMs ?? 1500;
  const RECONFIRM_HOLD = opts.reconfirmHoldMs ?? 15_000;
  type Frag = { name: string; text: string; startMs: number; endMs: number; lang?: string };
  type Group = { key: string; frags: Frag[]; lastAt: number; settled?: boolean };
  const groups = new Map<string, Group>();
  /** Per stream key, the frames fed to the lane, each stamped on the lane's own clock (`ts`, what
   *  `feedAudio` returned): the clock its segments' times are on, so a group's drafts and a quiet
   *  voice's segments select and cut exactly the audio they were heard in, capture gaps or not.
   *  Kept only as long as a group may need them. */
  const audio = new Map<string, { ts: number; pcm: Float32Array }[]>();
  const pending = new Set<Group>();          // groups whose reconfirmation is in flight
  const heldIds = new Set<string>();         // draft ids awaiting reconfirmation
  let reconfirmCalls = 0, readsOn = 0, reconfirmed = 0, promoted = 0, quietDropped = 0;
  /** Per stream key, on the lane's clock: each published quiet voice's segment (never reconfirmed), and the
   *  audio each used reconfirmation was given, whole frames and padding included. Whichever of the two
   *  is published second over the same audio yields, so no words are published twice. */
  type Span = { startMs: number; endMs: number };
  const quietSpans = new Map<string, Span[]>(), heardSpans = new Map<string, Span[]>();
  /** Per stream key, how far (lane clock) its groups' audio has been given out: the next group's begins there. */
  const givenTo = new Map<string, number>();
  const overlaps = (list: Span[] | undefined, a: number, b: number) => (list ?? []).some((x) => x.startMs < b && x.endMs > a);
  const remember = (m: Map<string, Span[]>, key: string, x: Span) => { const l = m.get(key) ?? []; l.push(x); if (l.length > 64) l.shift(); m.set(key, l); };
  /** A draft goes out only to a sink that takes drafts: elsewhere the fragment waits for its group's one
   *  confirmed segment (reconfirmed, or confirmed as it is), so nothing is published twice. */
  const publishFrag = (key: string, f: Frag, completed: boolean) =>
    completed ? sink.segment(segOf(f.name, key, f.text, f.startMs, f.endMs, true, f.lang))
      : sink.draft?.({ ...segOf(f.name, key, f.text, f.startMs, f.endMs, false, f.lang), confidence: 0 });
  /** Confirm a group's drafts as they are (back-pressure past the hold, a failed or empty answer, one that
   *  leaves out words they hold). */
  const promote = (g: Group, why: string) => {
    if (g.settled) return;
    g.settled = true; promoted++;
    for (const f of g.frags) publishFrag(g.key, f, true);
    log(`[gmeet-pipeline] [RECONFIRM-SKIPPED] ${g.key}: ${g.frags.length} draft(s) confirmed as they are (${why})`);
  };
  /** The whole frames fed between fromMs and toMs, cut to the sample at `lo` and `hi` (what another group
   *  or a quiet voice's published text holds on either side), and the lane time they span. */
  const sliceAudio = (key: string, fromMs: number, toMs: number, lo = -Infinity, hi = Infinity): { pcm: Float32Array; span?: Span } => {
    const parts = (audio.get(key) ?? []).filter((x) => x.ts + (x.pcm.length / 16) > fromMs && x.ts < toMs).map((x) => {
      const a = Math.max(0, Math.ceil((lo - x.ts) * 16)), b = Math.min(x.pcm.length, Math.floor((hi - x.ts) * 16));
      return { pcm: x.pcm.subarray(a, Math.max(a, b)), startMs: x.ts + a / 16 };
    }).filter((x) => x.pcm.length > 0);
    const pcm = new Float32Array(parts.reduce((n, x) => n + x.pcm.length, 0));
    let o = 0; for (const x of parts) { pcm.set(x.pcm, o); o += x.pcm.length; }
    const end = parts[parts.length - 1];
    return { pcm, span: end ? { startMs: parts[0].startMs, endMs: end.startMs + end.pcm.length / 16 } : undefined };
  };
  /** Where the voice that follows `fromMs` ends; `fromMs` itself when none does. */
  const voicedRest = (key: string, fromMs: number, hi: number): number => {
    const { pcm, span } = sliceAudio(key, fromMs, Infinity, fromMs, hi);
    if (!span || !mgr.hasVoice(pcm)) return fromMs;
    const loud = (x: { pcm: Float32Array }) => Math.sqrt(x.pcm.reduce((n, v) => n + v * v, 0) / x.pcm.length) >= mgr.silenceRmsThreshold;
    const end = (audio.get(key) ?? []).filter((x) => x.ts < hi && loud(x)).pop();
    return end ? Math.max(fromMs, Math.min(hi, end.ts + end.pcm.length / 16)) : fromMs;
  };
  const reconfirm = async (g: Group, goesOn: boolean): Promise<void> => {
    const first = g.frags[0], last = g.frags[g.frags.length - 1];
    const quiet = quietSpans.get(g.key) ?? [];
    if (overlaps(quiet, first.startMs, last.endMs)) { promote(g, 'a quiet voice\'s text lies within its drafts'); return; }
    // A group hears its own drafts' audio, and padding only where the audio is no other group's: up to
    // what the group before it was given, and past its own end only after a pause, once the lane owes
    // nothing more, or up to a quiet voice that follows (else that audio is the next window's).
    const from = Math.min(first.startMs, givenTo.get(g.key) ?? -Infinity);
    const next = Math.min(...quiet.filter((x) => x.endMs > last.endMs).map((x) => x.startMs));
    const to = Number.isFinite(next) ? next : !goesOn && mgr.isSettled(g.key) ? Infinity : last.endMs;
    const lo = Math.max(from, ...quiet.filter((x) => x.startMs < first.startMs).map((x) => x.endMs));
    // After a pause, a voice past the last draft is one whose answer was thrown away: heard here too.
    const rest = voicedRest(g.key, last.endMs, to);
    const { pcm, span } = sliceAudio(g.key, first.startMs - 300, rest + 300, lo, to);
    givenTo.set(g.key, Math.max(last.endMs, span?.endMs ?? 0));
    // Trim what no later group needs (groups of one key run in order).
    const kept = (audio.get(g.key) ?? []).filter((x) => x.ts + x.pcm.length / 16 > last.endMs - 300);
    audio.set(g.key, kept);
    if (pcm.length < 16000 * 0.5) { promote(g, 'audio too short to reconfirm'); return; }
    const holdUntil = Date.now() + RECONFIRM_HOLD;
    const overloaded = () => sttPressure?.backingOff() || mgr.finalsWait();
    while (overloaded() && Date.now() < holdUntil && !g.settled) await new Promise((r) => setTimeout(r, 250));
    if (g.settled) return;
    if (overloaded()) { promote(g, 'stt backing off'); return; }
    try {
      reconfirmCalls++;
      const prompt = lastReconfirmed.get(voiceOf(g.key));
      const r = await transcribe(g.key, pcm, prompt || undefined, pinOf(g.key));
      if (g.settled) return;                    // abandoned while in flight: the drafts were confirmed
      let text = (r?.text ?? '').replace(/\s+/g, ' ').trim();
      if (!text || isHallucination(text, { voiced: true })) { promote(g, 'empty answer'); return; }
      if (RECONFIRM_LOST_WORDS > 0) {
        const whole = await readOn(pcm, r, g.frags.map((f) => f.text).join(' '), RECONFIRM_LOST_WORDS, prompt, async (part, before) => {
          if (g.settled || overloaded()) return undefined;
          reconfirmCalls++; readsOn++;
          const more = await transcribe(g.key, part, before, pinOf(g.key));
          return isHallucination(more?.text ?? '', { voiced: true }) ? undefined : more;
        });
        if (g.settled) return;
        if (whole.lost) { promote(g, `the answer leaves out ${whole.lost.split(' ').length} words in a row`); return; }
        text = whole.text;
      }
      // A quiet voice's text published meanwhile over audio this answer heard: the drafts stand.
      if (!span || overlaps(quietSpans.get(g.key), span.startMs, span.endMs)) { promote(g, 'a quiet voice\'s text was published over its audio'); return; }
      remember(heardSpans, g.key, span);
      g.settled = true; reconfirmed++;
      const name = chanName.get(g.key) ?? first.name;
      sink.segment(segOf(name, g.key, text, first.startMs, rest, true, langOf(r?.language) ?? first.lang));
      for (const f of g.frags.slice(1)) sink.draft?.({ ...segOf(name, g.key, '', f.startMs, f.endMs, false, f.lang), confidence: 0 });
      lastReconfirmed.set(voiceOf(g.key), text.slice(-200));
    } catch (e) {
      opts.onError?.(e);
      promote(g, 'stt fault');
    }
  };
  /** `goesOn`: the group is full, and the speaker's next words may follow it at once. */
  const closeGroup = (key: string, goesOn = false) => {
    const g = groups.get(key);
    if (!g) return;
    groups.delete(key);
    if (!g.frags.length) return;
    pending.add(g);
    const p = reconfirm(g, goesOn).finally(() => {
      pending.delete(g);
      for (const f of g.frags) heldIds.delete(segOf(f.name, g.key, '', f.startMs, f.startMs, false).segment_id);
    });
    inflight.add(p);
    void p.finally(() => inflight.delete(p));
  };
  const lastReconfirmed = new Map<string, string>();
  const sweep = RECONFIRM_MS > 0 ? setInterval(() => {
    const now = Date.now();
    for (const [key, g] of [...groups]) if (now - g.lastAt >= RECONFIRM_IDLE && mgr.isSettled(key)) closeGroup(key);
  }, 250) : undefined;
  (sweep as { unref?: () => void } | undefined)?.unref?.();

  mgr.onSegmentConfirmed = (speakerId, speakerName, text, startMs, endMs, _segmentId, lang, quiet) => {
    if (!text.trim()) return;
    if (RECONFIRM_MS <= 0) { sink.segment(segOf(speakerName, speakerId, text, startMs, endMs, true, lang)); return; }
    if (quiet) {
      // A quiet voice's segment is final as it is and is never reconfirmed. Over audio a used
      // reconfirmation already heard it is left out (that answer may hold its words); otherwise it
      // closes the stream's open group first, whose reconfirmation then stops at its first sample.
      if (overlaps(heardSpans.get(speakerId), startMs, endMs)) {
        quietDropped++;
        log(`[gmeet-pipeline] [QUIET-EDGE] ${speakerId}: a quiet voice's segment over audio already reconfirmed left out`);
        return;
      }
      remember(quietSpans, speakerId, { startMs, endMs });
      closeGroup(speakerId);
      sink.segment(segOf(speakerName, speakerId, text, startMs, endMs, true, lang));
      return;
    }
    const f: Frag = { name: speakerName, text, startMs, endMs, lang };
    heldIds.add(segOf(speakerName, speakerId, '', startMs, startMs, false).segment_id);
    publishFrag(speakerId, f, false);           // shown at once, as a draft
    const g = groups.get(speakerId) ?? { key: speakerId, frags: [], lastAt: Date.now() };
    g.frags.push(f); g.lastAt = Date.now();
    groups.set(speakerId, g);
    if (endMs - g.frags[0].startMs >= RECONFIRM_MS) closeGroup(speakerId, true);
  };
  mgr.onSegmentPending = (speakerId, speakerName, text, startMs, lang) => {
    // A cleared lane draft whose id now carries a draft awaiting reconfirmation stays: the
    // reconfirmed segment (or the promotion) replaces it by id.
    if (RECONFIRM_MS > 0 && !text.trim() && heldIds.has(segOf(speakerName, speakerId, '', startMs, startMs, false).segment_id)) return;
    sink.draft?.({ ...segOf(speakerName, speakerId, text, startMs, startMs, false, lang), confidence: 0 });
  };

  const settle = async () => { while (inflight.size) await Promise.all([...inflight]); };
  // Close a finished turn: final-submit + emit (name is fixed on the key, so the late
  // transcribe can't be mislabeled), then free the stream after it has long settled.
  // The stream is freed only once it owes nothing: with STT answering in 5–30 s, a fixed delay
  // removed turns whose deferred final was still in flight, and their audio never reached the
  // transcript. The cap bounds a request that never answers (its loss is counted, loudly).
  const SETTLE_CAP = opts.closeSettleCapMs ?? 600_000;
  const closeTurn = (key: string) => {
    void mgr.flushSpeaker(key, true).catch(() => { /* nothing owed */ });
    const closedAt = Date.now();
    const tick = () => {
      if (mgr.isSettled(key) || Date.now() - closedAt > SETTLE_CAP) {
        closeGroup(key);
        mgr.removeSpeaker(key);
        const t2 = setTimeout(() => {
          if (![...pending].some((g) => g.key === key) && !groups.has(key)) {
            audio.delete(key); givenTo.delete(key); quietSpans.delete(key); heardSpans.delete(key);
            // An unnamed turn's voice ends with its stream.
            const voice = voiceOf(key);
            if (voice === JSON.stringify(['stream', key])) { langs.delete(voice); lastReconfirmed.delete(voice); }
            chanName.delete(key);
          }
        }, RECONFIRM_HOLD + 120_000);
        (t2 as { unref?: () => void }).unref?.();
        return;
      }
      const t = setTimeout(tick, 1000);
      (t as { unref?: () => void }).unref?.();   // don't keep the process alive for cleanup
    };
    const t = setTimeout(tick, 1000);
    (t as { unref?: () => void }).unref?.();
  };
  const coverageEvery = opts.coverageLogIntervalMs ?? 60_000;
  let lastCoverageLine = '';
  const logCoverage = (force = false) => {
    const line = formatCoverage(mgr.coverage());
    if (force || line !== lastCoverageLine) log(line);
    lastCoverageLine = line;
  };
  const coverageTimer = coverageEvery > 0 ? setInterval(() => logCoverage(), coverageEvery) : undefined;
  (coverageTimer as { unref?: () => void } | undefined)?.unref?.();

  let lastProgress = '';
  const reportProgress = (force = false) => {
    if (!opts.onProgress) return;
    const p = mgr.progress(), c = mgr.coverage();
    const report: TranscriptionProgress = {
      backlog_s: p.backlogSec, silence_s: p.silentForSec < 0 ? null : p.silentForSec,
      captured_s: c.capturedSec, transcribed_s: c.transcribedSec,
    };
    // Unchanged reports are not repeated (silence alone ticking is not news while nothing is behind).
    const key = `${report.backlog_s}|${report.captured_s}|${report.transcribed_s}|${report.backlog_s > 0 ? report.silence_s : ''}`;
    if (!force && key === lastProgress) return;
    lastProgress = key;
    try { opts.onProgress(report); } catch { /* a progress consumer must never disturb the lane */ }
  };
  const progressEvery = opts.progressIntervalMs ?? 5000;
  const progressTimer = opts.onProgress && progressEvery > 0 ? setInterval(() => reportProgress(), progressEvery) : undefined;
  (progressTimer as { unref?: () => void } | undefined)?.unref?.();

  return {
    feedAudio: (channel, glowName, pcm, tsMs) => {
      let st = chan.get(channel);
      // A channel-turn ends on EITHER a silence gap OR a confident glow-name CHANGE.
      // The glow-change case is the one overlap breaks: a channel rotates to a new
      // speaker mid-stream with NO silence gap, so the gap alone would hold the stale
      // name (the wrong-name case). A different single glow IS the rotation signal.
      const gapOnset = !!st && tsMs - st.lastMs > ONSET_GAP;
      const glowRotation = !!st && !!glowName && st.name !== UNKNOWN && glowName !== st.name;
      if (!st || gapOnset || glowRotation || forgotten(st.key)) {
        // TURN ONSET / rotation: close the previous turn and open a fresh stream named
        // from the glow lit RIGHT NOW (fixed for the turn — held through overlap below).
        if (st && !forgotten(st.key)) closeTurn(st.key);
        const turn = (st ? st.turn : 0) + 1;
        const base = opts.channelKey?.(channel) ?? `ch-${channel}`;
        const key = `${base}:${turn}`;
        channelOfLane.set(base, channel);
        st = { key, name: glowName || UNKNOWN, lastMs: tsMs, turn };
        chan.set(channel, st);
        // A channel's successive turns form one publication-order group: a later turn's words never
        // publish ahead of an earlier turn's still being transcribed (bounded by orderHoldMs).
        mgr.addSpeaker(key, st.name, base);
      } else if (st.name === UNKNOWN && glowName) {
        // Onset was during overlap (no single glow) → opened UNKNOWN; a confident single
        // glow has now appeared early in the turn → adopt it (upgrade unknown→name only).
        st.name = glowName;
        mgr.updateSpeakerName(st.key, glowName);
      }
      st.lastMs = tsMs;
      chanName.set(st.key, st.name);
      const laneMs = mgr.feedAudio(st.key, pcm, tsMs);
      // A frame the lane did not buffer has no place on its clock and is never heard again.
      if (RECONFIRM_MS > 0 && laneMs !== undefined) {
        const fr = audio.get(st.key) ?? [];
        fr.push({ ts: laneMs, pcm: pcm.slice() });
        // Bound: never more than 3 groups' worth of audio per stream.
        let total = fr.reduce((n, x) => n + x.pcm.length, 0);
        while (total > 16 * RECONFIRM_MS * 3 && fr.length > 1) total -= fr.shift()!.pcm.length;
        audio.set(st.key, fr);
      }
    },
    forget: (channel) => {
      const st = chan.get(channel);
      if (!st) return;
      const base = channelOf(st.key);
      const own = (key: string) => channelOf(key) === base;
      for (const seg of [...shownDrafts.values()]) if (own(seg.speaker_key ?? '')) sink.draft?.({ ...seg, text: '' });
      forgottenTo.set(base, st.turn);
      mgr.forgetGroup(base);
      for (const g of [...groups.values(), ...pending]) if (own(g.key)) { g.settled = true; g.frags = []; groups.delete(g.key); }
      for (const kept of [audio, givenTo, quietSpans, heardSpans]) {
        for (const key of [...kept.keys()]) if (key === base || own(key)) kept.delete(key);
      }
      // A voice's language and last words are kept by `voiceOf`, whose second part names the channel or stream.
      const ownVoice = (voice: string) => { try { return own(String(JSON.parse(voice)[1] ?? '')); } catch { return false; } };
      for (const kept of [langs, lastReconfirmed]) for (const voice of [...kept.keys()]) if (ownVoice(voice)) kept.delete(voice);
    },
    flush: async () => { for (const st of chan.values()) await mgr.flushSpeaker(st.key, true); await settle(); },
    coverage: () => mgr.coverage(),
    progress: () => mgr.progress(),
    missingRanges: () => mgr.missingRanges(),
    // A lane is named by its channel number, never by the identity the host may key it with.
    laneLevels: () => mgr.laneLevels().map((l) => ({ ...l, lane: `ch-${channelOfLane.get(l.lane) ?? '?'}` })),
    abandon: () => {
      mgr.removeAll();
      // The host will not wait: drafts still open or being reconfirmed are confirmed as they are.
      for (const key of [...groups.keys()]) { const g = groups.get(key)!; groups.delete(key); promote(g, 'stop budget'); }
      for (const g of [...pending]) promote(g, 'stop budget');
    },
    dispose: async () => {
      for (const st of chan.values()) await mgr.flushSpeaker(st.key, true);
      // The final pass: nothing captured is given up while there is time to transcribe it. A window that fails is
      // sent again without waiting for the answers to the others; the client paces what an overloaded service gets.
      const deadline = Date.now() + (opts.finalPassMs ?? 120_000);
      let pass = 0;
      while (mgr.hasUnfinished() && Date.now() < deadline) {
        if (pass++ === 0) log(`[gmeet-pipeline] final pass: audio still owed a transcript — retrying until it lands`);
        mgr.retryNow();
        await new Promise((r) => setTimeout(r, 100));
      }
      await settle();                            // past the deadline nothing is sent again; what is out may still land
      mgr.removeAll();
      // Every open group is reconfirmed now (or confirmed as it is) before the lane completes.
      for (const key of [...groups.keys()]) closeGroup(key);
      await settle();
      for (const g of [...pending]) promote(g, 'dispose');
      if (sweep) clearInterval(sweep);
      if (RECONFIRM_MS > 0) log(`[gmeet-pipeline] [RECONFIRM] reconfirmed=${reconfirmed} confirmed-as-drafted=${promoted} requests=${reconfirmCalls} read-on=${readsOn} quiet-left-out=${quietDropped}`);
      if (coverageTimer) clearInterval(coverageTimer);
      if (progressTimer) clearInterval(progressTimer);
      logCoverage(true);
      reportProgress(true);
      await sink.finalize();
    },
  };
}
