/**
 * invocation.v1 boot config (P14) — the bot's "constructor".
 *
 * The container is started with ONE JSON env var, `VEXA_BOT_CONFIG`, holding an
 * `invocation.v1` object. We validate it at boot against the PUBLISHED schema
 * (`meetings/shared/contracts/invocation.v1/invocation.schema.json`, loaded by PATH — the
 * goldens are the spec, P8) with ajv — the same validator the contract's own
 * `validate.mjs` uses, so the bot can NEVER drift from the contract. A parse/validation
 * failure is fatal: the caller maps it to a lifecycle.v1 `failed` / `validation_error`
 * (fail-fast, P14). Secrets ride in this contract (token / S3 keys) —
 * never logged (P14/P15).
 *
 * `Invocation` is the typed view the rest of the bot depends on. It is a hand-written
 * mirror of the schema's `#/$defs/Invocation` (no zod — zero new runtime deps; ajv is the
 * single source of truth at runtime, this interface is the compile-time shadow).
 */
import { Ajv2020 } from 'ajv/dist/2020.js';
import type { Ajv, ValidateFunction } from 'ajv';
import addFormatsDefault from 'ajv-formats';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { settingProblem } from './language-setting.js';

// ajv-formats is CommonJS: under verbatimModuleSyntax its default export is not typed as callable.
const addFormats = addFormatsDefault as unknown as (ajv: Ajv) => Ajv;

// 'discord' is here only because the type mirrors invocation.v1: its bot is a service of its own
// (meetings/discord-bot).
export type Platform = 'google_meet' | 'zoom' | 'teams' | 'jitsi' | 'voice_note' | 'vexa_call' | 'discord' | 'nextcloud_talk';
export type TranscriptionTier = 'realtime' | 'deferred';

/** True for platforms that ride the MIXED capture lane (one combined WebRTC audio
 *  stream + pyannote separation); google_meet rides the per-channel gmeet lane.
 *  The ONE predicate the browser hook, the capture bridge, and the pipeline pick
 *  must all agree on — never restate it inline. */
export function isMixedLanePlatform(p: Platform | string): boolean {
  return p === 'zoom' || p === 'teams' || p === 'jitsi' || p === 'nextcloud_talk';
}

/** True for mixed-lane platforms whose per-participant WebRTC streams are confirmed stable
 *  (one track per person, no remapping) — captured PER-TRACK and transcribed through the
 *  per-channel (gmeet) engine instead of the pyannote mix. Zoom is verified live (10 stable
 *  streams, 0 teardowns). Teams/Jitsi stay on the mix until witnessed the same way — a Teams
 *  active-speaker SLOT model would defeat per-track, so it is NOT assumed. Both the capture
 *  bridge (which capture) and the pipeline pick (which engine) read THIS one predicate.
 *
 *  TODO(jitsi): add Jitsi here once a live call shows that each of its remote tracks stays one
 *  participant's. Today its tracks are joined and separated again by a model (`capture/page/mixed.ts`,
 *  `transcription/lanes/mixed.ts`). */
export function isPerTrackLanePlatform(p: Platform | string): boolean {
  // Nextcloud Talk's Janus SFU subscribes each participant on its own connection: one stable track each.
  return p === 'zoom' || p === 'nextcloud_talk';
}

/** Whether nothing may be kept before the bot can read the meeting's chat. On Teams and Zoom the chat is in the page only
 *  while a panel is open, so words the bot has to read there always ask for it, also from a sender that does not say so. */
export function readsChatFirst(inv: Pick<Invocation, 'platform' | 'chatReadFirst' | 'chatStopWords' | 'chatLeaveOutWords'>): boolean {
  return inv.chatReadFirst === true || ((inv.platform === 'teams' || inv.platform === 'zoom')
    && !!(inv.chatStopWords?.length || inv.chatLeaveOutWords?.length));
}

/** invocation.v1 `VoiceNote`: the note's stream and its limits (present iff platform is voice_note). */
export interface VoiceNote {
  audioStream: string;
  maxDurationSec: number;
  idleTimeoutSec?: number;
  speakerName?: string;
}

/** invocation.v1 `Call`: the LiveKit room the listener joins (present iff platform is vexa_call). */
export interface Call {
  /** The LiveKit server as the bot reaches it (ws:// or wss://). */
  url: string;
  /** The server is the user's own and not this deployment's: it is reached only through `adapters/livekit-guarded.ts`. */
  ownServer?: boolean;
  room: string;
  /** The listener's own token: subscribe-only, this room only. */
  token: string;
  maxDurationSec: number;
  /** How long an emptied room is given before the call ends. */
  emptyGraceSec?: number;
  /** How long the listener waits for the first participant. */
  firstJoinTimeoutSec?: number;
  /** Transcribe the audio of a screen a participant shares (policy; absent ⇒ on). */
  screenShareAudio?: boolean;
}

/** invocation.v1 `Source`: the platform itself hands over the sound; no browser opens. */
export interface OfficialSource {
  kind: string;
  /** SECRET: what this one meeting needs to reach the source. Each source checks its own. Never logged. */
  grant?: Record<string, unknown>;
}

/** Whether the platform's speaking hint is the server's own voice verdict for a named participant (Jitsi's
 *  dominant speaker, which follows a new voice by 0.3 to 1.5 s), and not a tile that may light on noise: the
 *  mixed lane then takes a short turn by a new name for a real reply. `VEXA_JITSI_HINT_CUTS=off` treats
 *  Jitsi's hint as such a tile. */
export function hintIsVerdictFor(p: Platform | string, env: NodeJS.ProcessEnv = process.env): boolean {
  return p === 'jitsi' && env.VEXA_JITSI_HINT_CUTS !== 'off';
}

export interface AutomaticLeave {
  waitingRoomTimeout?: number;
  noOneJoinedTimeout?: number;
  everyoneLeftTimeout?: number;
}

/** The compile-time mirror of invocation.v1 `#/$defs/Invocation` (ajv is the runtime truth). */
export interface Invocation {
  // ── what to join (required: platform, meetingUrl, botName, redisUrl) ──
  platform: Platform;
  meetingUrl: string | null;
  botName: string;
  passcode?: string;
  nativeMeetingId?: string;
  voiceNote?: VoiceNote;
  call?: Call;
  source?: OfficialSource;
  // ── identity / control plane ──
  token?: string;
  connectionId?: string;
  meeting_id?: number;
  container_name?: string;
  redisUrl: string;
  meetingApiCallbackUrl?: string;
  // ── transcription ──
  language?: string | null;
  task?: string | null;
  allowedLanguages?: string[];
  transcribeEnabled?: boolean;
  transcriptionTier?: TranscriptionTier;
  transcriptionServiceUrl?: string;
  transcriptionServiceToken?: string;
  transcriptionModel?: string | null;
  transcriptionServiceOwner?: 'vexa' | 'customer';
  // ── recording ──
  recordingEnabled?: boolean;
  captureSignalEnabled?: boolean;
  captureModes?: string[];
  recordingUploadUrl?: string;
  // ── lifecycle timeouts ──
  automaticLeave?: AutomaticLeave;
  reconnectionIntervalMs?: number;
  // ── voice agent (gates acts.v1 voice commands; DEFERRED in this increment) ──
  voiceAgentEnabled?: boolean;
  defaultAvatarUrl?: string;
  videoReceiveEnabled?: boolean;
  cameraEnabled?: boolean;
  // ── authenticated meeting bot (persistent browser context from S3) ──
  authenticated?: boolean;
  userdataS3Path?: string;
  s3Endpoint?: string;
  s3Bucket?: string;
  s3AccessKey?: string;
  s3SecretKey?: string;
  /** where the authenticated bot PUTs its session-profile.v1 write-back (sent only in authenticated mode) */
  sessionWritebackUrl?: string;
  /** where an authenticated bot GETs a saved bot account's session-profile.v1 profile before launch (sent only in authenticated mode) */
  sessionRestoreUrl?: string;
  /** the operator's meeting-host allowance (meeting-api VEXA_MEETING_HOST_ALLOW): exact host names and
   *  CIDRs the browser's navigations may also reach when they resolve privately */
  meetingHostAllow?: string[];
  // ── chat consent (chat-consent.ts; on the platforms whose chat the bot writes and reads: google_meet, jitsi, teams, zoom) ──
  /** posted once into the meeting chat the moment the bot is admitted */
  chatNotice?: string;
  /** keep nothing before `chatNotice` is in the chat, and leave if it cannot be posted (reason `chat_notice_not_posted`) */
  chatNoticeFirst?: boolean;
  /** keep nothing before the chat can be read, and leave when it cannot be (reason `chat_not_readable`) */
  chatReadFirst?: boolean;
  /** whole chat lines from another participant that make the bot leave (`completed`, reason `chat_stop:<word>`) */
  chatStopWords?: string[];
  /** where each participant's live sound is sent (participant-audio.v1), and the secret both sides prove; absent ⇒ off */
  participantAudio?: { url: string; secret: string };
  /** whole chat lines that leave their writer out of the capture while the bot stays (google_meet, zoom; no recording, no tape) */
  chatLeaveOutWords?: string[];
}

/** One person can be left out only where the bot is told who is speaking, and only of what it hears speaker by speaker:
 *  the recording and the raw copy hold everybody. */
function leaveOutProblem(inv: Invocation): string | undefined {
  if (!inv.chatLeaveOutWords) return undefined;
  if (inv.platform !== 'google_meet' && inv.platform !== 'zoom') return `not available on ${inv.platform}`;
  if (!inv.chatNotice || !inv.chatNoticeFirst) return 'needs chatNotice and chatNoticeFirst: people have to know the word before they are heard';
  if (inv.recordingEnabled) return 'not together with recordingEnabled';
  if (inv.captureSignalEnabled !== false) return 'needs captureSignalEnabled: false';
  return undefined;
}

/** Thrown when VEXA_BOT_CONFIG is missing / not JSON / off-contract. The composition root
 *  maps this to lifecycle.v1 failed(validation_error, failure_stage=requested). */
export class InvocationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'InvocationError';
  }
}

const HERE = dirname(fileURLToPath(import.meta.url));
// src/ → ../../shared/contracts/invocation.v1/  (meetings/bot/src → meetings/shared/contracts/…)
const SCHEMA_PATH = join(HERE, '..', '..', '..', 'shared', 'contracts', 'invocation.v1', 'invocation.schema.json');

interface Validator { ajv: Ajv; validate: ValidateFunction }
let _validator: Validator | undefined;
function validator(): Validator {
  if (_validator) return _validator;
  const schema = JSON.parse(readFileSync(SCHEMA_PATH, 'utf8'));
  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  ajv.addSchema(schema);
  const validate = ajv.compile({ $ref: `${schema.$id}#/$defs/Invocation` });
  _validator = { ajv, validate };
  return _validator;
}

/** Parse + validate a raw JSON string against invocation.v1, or throw InvocationError. */
export function parseInvocation(raw: string | undefined): Invocation {
  if (!raw || !raw.trim()) throw new InvocationError('invocation.v1: VEXA_BOT_CONFIG env is missing or empty');
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch (e) {
    throw new InvocationError(`invocation.v1: VEXA_BOT_CONFIG is not valid JSON — ${(e as Error).message}`);
  }
  const { ajv, validate } = validator();
  if (!validate(data)) {
    throw new InvocationError(`invocation.v1: VEXA_BOT_CONFIG failed validation — ${ajv.errorsText(validate.errors)}`);
  }
  // The language pair is a transcription-language.v1 setting: codes, and a language that belongs
  // to a non-empty list. The schema types the fields; the pair's meaning is checked here.
  const languageProblem = settingProblem(data as Invocation);
  if (languageProblem) {
    throw new InvocationError(`invocation.v1: VEXA_BOT_CONFIG transcription language — ${languageProblem}`);
  }
  const leaveOut = leaveOutProblem(data as Invocation);
  if (leaveOut) throw new InvocationError(`invocation.v1: VEXA_BOT_CONFIG chatLeaveOutWords — ${leaveOut}`);
  return data as Invocation;
}

/** Boot helper — read VEXA_BOT_CONFIG from the environment and validate it (P7: config by env). */
export function loadInvocation(env: NodeJS.ProcessEnv = process.env): Invocation {
  return parseInvocation(env.VEXA_BOT_CONFIG);
}
