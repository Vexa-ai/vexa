/**
 * The bot's PORTS (hexagonal) — the seams the orchestrator core depends on, so the whole
 * control flow is offline-provable (L2). The core NEVER imports Playwright / redis / http /
 * a browser; it speaks only these interfaces + the contract types. The real transports are
 * ADAPTERS injected at the composition root (src/index.ts):
 *
 *   JoinDriver      → @vexa/join + @vexa/remote-browser   (a real browser joins the meeting)
 *   Pipeline        → @vexa/{gmeet,mixed}-pipeline + @vexa/transcribe-whisper + @vexa/recording
 *   TranscriptSink  → redis stream / bus (transcript.v1 egress)
 *   LifecycleSink   → HTTP callback to meeting-api (lifecycle.v1)
 *   ActsSource      → redis pub/sub subscriber (acts.v1)
 *   RecordingSink   → @vexa/recording assembler → upload
 *
 * The L2 harness substitutes in-memory FAKES for every one of these (no client libs needed).
 */
import type { BotStatus, FailureStage, LifecycleEvent, Act, ActAction, TranscriptSegment } from '../config/index.js';

/** The outcome of the join+admission attempt (an Anti-Corruption verdict, P5 — the
 *  platform's many failure modes translated into the bot's vocabulary). `invalid`: the launch lacks a setting the
 *  meeting needs, so no attempt can pass until the launch changes. */
export type JoinOutcome = 'admitted' | 'rejected' | 'timeout' | 'blocked' | 'auth_missing' | 'not_found' | 'invalid' | 'error';

/** A join verdict that CARRIES its human reason text. A non-admitted platform failure is born with
 *  a message (the @vexa/join AdmissionError text: "auth_required: …", "host did not start …") — but
 *  the bare `JoinOutcome` enum throws that message away, so the orchestrator's terminal `failed`
 *  used to arrive with `completion_reason` set and `reason` NULL, and meeting-api synthesized the
 *  uninformative "Bot exited with code N; reason: None" (#926). A driver MAY return this instead of
 *  a bare outcome to pass the real cause all the way to the lifecycle row. */
export interface JoinResult {
  outcome: JoinOutcome;
  /** The human cause text (e.g. the AdmissionError message). Rides onto lifecycle.v1 `reason`. */
  reason?: string;
  /** The measurements + platform signal behind the verdict (#1059/#1058). Optional: a driver that
   *  supplies none still produces a classified terminal, just a less precise one. */
  signals?: JoinSignals;
}

/** What the join attempt OBSERVED, as opposed to what it concluded (#1059, #1058).
 *
 *  The verdict enum alone cannot tell a ~20s platform refusal from a ~13min lobby expiry — both
 *  arrive as a non-admission — so the two production populations collapsed into one label. These
 *  are the measurements that separate them, gathered by the driver (the only layer holding a clock
 *  that starts when navigation does) and classified by `join/evidence.ts`.
 *
 *  Every field is optional and every consumer treats absence as "not measured", never as zero: a
 *  fabricated timing is worse than a missing one. */
export interface JoinSignals {
  /** ms from join start to the FIRST lobby/`awaiting_admission` report. Absent ⇒ never got there. */
  timeToLobbyMs?: number;
  /** ms spent waiting in the lobby before the verdict landed. */
  timeInLobbyMs?: number;
  /** ms from join start to the verdict — the "time to death" #1058 measured in production. */
  totalMs?: number;
  /** The lobby budget the control plane ISSUED for this run (`automaticLeave.waitingRoomTimeout`).
   *  A wait is only an expiry relative to the deadline we ourselves handed the bot. */
  lobbyBudgetMs?: number;
  /** Did the bot ever observe the waiting room? `false` is a POSITIVE finding (it was on the page
   *  and no lobby appeared), distinct from `undefined` (nobody looked). */
  reachedLobby?: boolean;
  /** The raw platform signal that triggered the verdict — the DOM state or the thrown message. */
  detail?: string;
  /** What the platform itself returned at a refusal: the refusing call, its HTTP status and
   *  body, and the refusal element's text. Same shape for every platform; meeting-api redacts it. */
  platformResponse?: { call?: string; status?: number; body?: string; page_text?: string;
    refused_at?: string; cta?: string };
}

/** One intermediate lifecycle report from the join driver. `detail.reason` is the platform-side
 *  cause the join layer named (on `needs_help`: why it summoned a human, e.g. `consent_required`). */
export type JoinReport = (s: BotStatus, detail?: { reason?: string }) => void | Promise<void>;

/** Drives the platform join. The real adapter wraps @vexa/join.joinMeeting + admission
 *  watchers + the removal monitor over a @vexa/remote-browser page. */
export interface JoinDriver {
  /** Join + await admission. `report` fires on each intermediate lifecycle state
   *  (awaiting_admission / needs_help / active). Resolves with the verdict — a bare `JoinOutcome`
   *  or a `JoinResult` that also carries the failure's human reason text (#926). */
  join(report: JoinReport): Promise<JoinOutcome | JoinResult>;
  /** Watch for being removed from the meeting while active; returns a stop fn. */
  onRemoval(cb: () => void): () => void;
  /** Leave the meeting (best-effort; never throws fatally). */
  leave(reason: string): Promise<void>;
  /** Withdraw a PENDING join request from the waiting room / pre-join screen (Bug 2): cancel the
   *  ask-to-join (Teams/Meet have a Cancel affordance) and, as a guaranteed drop, close the page so
   *  the request is abandoned even where no cancel button is reachable. Best-effort; never throws. */
  withdraw(reason: string): Promise<void>;
  /** The `JoinSignals` as of the last join attempt's exit (#1059). OPTIONAL — a driver that does not
   *  measure simply reports less. It exists because the two paths that lose a `JoinResult` entirely
   *  still need evidence: a non-`AdmissionError` THROW (its stack unwinds past every return) and a
   *  pre-active ABORT (the user stopped us mid-lobby, so the join never returns at all). MUST NOT
   *  throw — the orchestrator calls it while already handling a failure. */
  lastSignals?(): JoinSignals | undefined;
  /** A PNG of the page as it is now, for the join-failure evidence (join/screenshot.ts). OPTIONAL —
   *  a driver with no page (a call, a voice note) has none. MUST NOT throw. */
  screenshot?(): Promise<Buffer | undefined>;
}

/** Turns the measurements of a join that did not end in admission into the `join_evidence` block
 *  (`join/evidence.ts`). No block is better than a terminal report that was never sent. */
export type JoinEvidenceBuilder = (
  outcome: Exclude<JoinOutcome, 'admitted'> | 'stopped',
  stage: FailureStage | undefined,
  signals?: JoinSignals,
) => LifecycleEvent['join_evidence'] | undefined;

/** The capture → lane → STT → transcript/recording engine. The orchestrator starts/stops
 *  it; the real impl wires @vexa/{gmeet,mixed}-pipeline + capture + STT; the L2 fake is a
 *  no-op that records start/stop. */
export interface Pipeline {
  start(): Promise<void>;
  /** With `budgetMs`, the stop takes at most that long: audio the engine has not transcribed by then is recorded
   *  as missing. Without it, the engine's own budget holds. */
  stop(budgetMs?: number): Promise<void>;
  /** Stop what feeds the engine and nothing more: after it nothing of the meeting is heard or recorded, and the engine
   *  may still be finishing the words it is owed. */
  stopCapture?(): Promise<void>;
}

/** transcript.v1 egress — the engine pushes speaker-attributed segments here; the real
 *  adapter publishes them to the redis stream / bus consumed by the collector. */
export interface TranscriptSink {
  publish(segment: TranscriptSegment): Promise<void>;
  /** Withdraw previously-published segments by id. The mixed lane republishes its pending tail as a
   *  FULL-REPLACE block; when an id drops out of that block (confirmed under a new id, tail shrank, or
   *  turn closed) it must be actively retracted, because the collector's stream is append-only and the
   *  terminal upserts by id — without this a stale pending draft lingers as a duplicate. Optional so
   *  lanes/adapters that don't produce retractable drafts (or test fakes) need not implement it. */
  retract?(segmentIds: string[]): Promise<void>;
  /** How far transcription is behind capture: seconds of audio not yet transcribed, seconds since
   *  the speaker was last heard (null before any speech), and whether the final pass is running.
   *  Lets a viewer tell a quiet room from a transcript that is catching up. Optional. */
  progress?(p: TranscriptionProgressReport): Promise<void>;
  /** Wait, at most `budgetMs`, until every finished segment has been taken. Never rejects. */
  settle?(budgetMs: number): Promise<void>;
}

/** The outcome of one acts.v1 `chat_send` that carried an `id`, as the bot reports it to meeting-api
 *  (transcript.v1 `ChatSendResult`, on the same signed stream as the transcript): `posted` only once
 *  the line showed in the meeting chat, otherwise the sender's failure reason. */
export interface ChatSendReport {
  id: string;
  posted: boolean;
  reason?: string;
}

/** The answer to an acts.v1 command the bot cannot carry out (transcript.v1 `ActResult`, on the same
 *  signed stream as the transcript). */
export interface ActReport {
  action: ActAction;
  outcome: 'not_supported';
}

export interface TranscriptionProgressReport {
  backlog_s: number;
  silence_s: number | null;
  finishing: boolean;
}

/** The reachability verdict of the FIRST (load-bearing) lifecycle emit (#530). `reachable` iff
 *  the primary control-plane channel answered AT ALL — a 2xx OR a non-2xx HTTP response both
 *  prove the channel is up (P18's "can I reach my dependency?" answered yes); only when EVERY
 *  attempt fails at the network layer (no response — the CNI-programming-lag signature) is it
 *  `unreachable`. */
export type PrimaryReachability = 'reachable' | 'unreachable';

/** lifecycle.v1 egress — the orchestrator emits one status report per transition. The real
 *  adapter POSTs to meeting-api's callback; the L2 fake records the sequence to assert. */
export interface LifecycleSink {
  emit(event: LifecycleEvent): Promise<void>;
  /** Emit the LOAD-BEARING first `joining` event AND report whether the primary control-plane
   *  channel is reachable — the reachability gate (#530, P18). Reachable ⇒ the orchestrator
   *  proceeds with ZERO added latency (the secondary channel is never probed). OPTIONAL: sinks
   *  that don't implement it (the console/self-host sink, most test fakes) are treated as always
   *  reachable — no gate, so nothing that lacks a control plane is ever blocked from joining. */
  emitReachable?(event: LifecycleEvent): Promise<PrimaryReachability>;
}

/** The SECONDARY control-plane channel probe (#530) — consulted ONLY when the first `joining`
 *  emit is `unreachable` on the primary channel. The live adapter PINGs redis; `true` iff up.
 *  Either-channel-up ⇒ the bot can still report ⇒ proceed; BOTH down ⇒ refuse to join. */
export interface ControlPlaneProbe {
  /** Probe the secondary channel (redis). Returns `true` iff reachable. MUST NOT throw — a probe
   *  fault resolves to `false` (unreachable) at the adapter. */
  probeSecondary(): Promise<boolean>;
}

/** acts.v1 ingress — the control plane's command bus. The real adapter subscribes to the
 *  redis pub/sub channel; the L2 fake lets the test drive acts directly. Returns an
 *  unsubscribe fn. */
export interface ActsSource {
  subscribe(handler: (act: Act) => void | Promise<void>): () => void;
}

/** Active-phase aloneness verdict source. Missing capture fails closed inside the adapter. */
export interface AlonenessSource {
  onAlone(callback: () => void): () => void;
}

/** recording.v1 sink — accumulates capture chunks and assembles the master. The real
 *  adapter is @vexa/recording's assembler → upload; the orchestrator only signals close. */
export interface RecordingSink {
  /** End the recording. What it returns settles once every chunk handed to it is delivered or given up. */
  close(key: string): void | Promise<void>;
}

/** One captured-signal.v1 frame as it crosses the capture-bridge tap — the VERBATIM raw
 *  signal a live bug rides on, BEFORE it enters the pipeline. Mirrors the `@vexa/capture-codec`
 *  binary frame shape (the JSONL tape's per-frame record), so a stored stream replays through
 *  the EXACT pipeline offline (O-TEL-2). `pcm` is base64 of the Float32 PCM bytes (little-endian),
 *  exactly what the codec puts on the wire. `lane` distinguishes the gmeet per-channel path from
 *  the single mixed stream. The sink derives `seq`/`rms` if the bridge doesn't supply them. */
export interface CapturedFrame {
  seq?: number;                     // monotone per-session frame ordinal (sink assigns if absent)
  ts: number;                       // CAPTURE epoch ms — carried from the frame, NEVER restamped
  speakerIndex: number;             // CHANNEL id (999 = mixed, 1000 = the local "You" mic)
  speakerName?: string;             // glow name bound at capture (gmeet), when known
  hint?: string;                    // mixed-lane "who is lit" hint name (active-speaker), when present
  pcm: string;                      // base64 of the Float32 PCM bytes (LE) — codec wire payload
  pcm_len: number;                  // PCM sample count (Float32 elements)
  rms?: number;                     // root-mean-square level (sink computes if absent)
  lane: 'gmeet' | 'mixed';          // which pipeline lane this frame feeds
}

/** One captured-signal.v1 OUT-OF-BAND speaker hint as it crosses the capture bridge. The mixed
 *  lane carries ONE audio stream and names it from active-speaker hints delivered on their own
 *  channel — so the hints are not on any CapturedFrame, and a session without them cannot
 *  reproduce attribution offline. `t` shares the audio frames' epoch-ms clock. (gmeet binds its
 *  glow name onto the frame itself and emits none.) */
export interface HintEvent {
  type: 'hint';
  t: number;                        // hint epoch ms — SAME clock domain as CapturedFrame.ts
  name: string;                     // who the platform reports as active
  isEnd?: boolean;                  // marks the END of that speaker's turn
  lane?: 'gmeet' | 'mixed';
}

/** TelemetrySink port — the OPTIONAL dual-sink the capture bridge tees raw frames into, BEFORE
 *  the pipeline. The real adapter persists captured-signal.v1 (file/store); when unset the tap is
 *  a single undefined-check (zero overhead — the proven capture path is never altered). The
 *  pipeline path is wholly independent of whether this is present. */
export interface TelemetrySink {
  /** Tee one raw capture frame. MUST NOT throw into the capture path (the bridge calls it
   *  fire-and-forget); the adapter swallows + logs its own faults. */
  captureFrame(frame: CapturedFrame): void;
  /** Tee one out-of-band speaker hint. OPTIONAL so older sinks keep compiling; a recorder that
   *  omits it stores a mixed-lane session that can never reproduce attribution. Same
   *  fire-and-forget contract as captureFrame. */
  captureHint?(hint: HintEvent): void;
}

/** Why a chat line did not reach the meeting. */
export type ChatSendFailure =
  | 'unsupported_platform'  // the platform's bot has no chat sender
  | 'no_composer'           // no visible chat composer, even after opening the panel
  | 'not_landed'            // written and sent, but the line never showed in the message list
  | 'no_chat_api'           // the page has no sender (bundle missing / jitsi conference API absent)
  | 'page_error'            // the page-side sender threw
  | 'empty_text'
  | 'chat_restricted'       // the chat is off, or a line to everyone is not allowed; nothing was sent
  | 'not_typed'             // the composer did not take the whole text; nothing was sent
  | 'stop_word';            // the line is one of the bot's own stop words, on a platform where its own lines may count too

/** The outcome of one chat_send: sent only once the line is in the meeting. `unseen`: it went out, but the page has no
 *  list of messages to find it in. */
export type ChatSendResult = { sent: true; via: string; unseen?: true } | { sent: false; reason: ChatSendFailure };
