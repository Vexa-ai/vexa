// The shapes of the API's answers, as the dashboard reads them.
// Vexa API Types

export type Platform = "google_meet" | "teams" | "zoom" | "jitsi" | "nextcloud_talk" | "discord" | "vexa_call" | "browser_session" | "voice_note";

export type MeetingStatus =
  | "idle"
  | "scheduled"
  /** A bot asked for over the account's bot limit, waiting for a free place. */
  | "queued"
  | "requested"
  | "joining"
  | "awaiting_admission"
  | "active"
  | "needs_help"
  /** The name older rows still carry for needs_help. */
  | "needs_human_help"
  | "stopping"
  | "completed"
  | "failed";

export interface Meeting {
  id: string;
  platform: Platform;
  platform_specific_id: string;
  status: MeetingStatus;
  start_time: string | null;
  end_time: string | null;
  bot_container_id: string | null;
  data: MeetingData;
  created_at: string;
  updated_at?: string;
}

// Status transition record from Vexa API
export interface StatusTransition {
  from: MeetingStatus | string;
  to: MeetingStatus | string;
  timestamp: string;
  source?: string;
  reason?: string;
  completion_reason?: string;
  container_id?: string;
  finalized_by?: string;
}

/** The language setting of a meeting's bot: no language is automatic detection, among the list when one is given. */
export interface TranscriptionLanguage {
  language: string | null;
  allowed_languages: string[];
  source?: string;
}

/** The language a running bot is set to: a code, "auto", or undefined when the meeting holds no setting. */
export function botLanguage(data?: MeetingData): string | undefined {
  const setting = data?.transcription_language;
  if (!setting) return undefined;
  return setting.language ?? "auto";
}

/** What a listener should know of the stretches missing from a meeting's recordings, or null when none is. */
export function recordingGapNotice(recordings: RecordingData[]): string | null {
  const incomplete = recordings.filter((r) => r.incomplete);
  if (!incomplete.length) return null;
  const gaps = incomplete.flatMap((r) => r.gaps ?? []);
  if (!gaps.length) return "Parts of this meeting's recordings are missing.";
  const seconds = Math.max(1, Math.round(gaps.reduce((sum, g) => sum + (g.end_ms - g.start_ms), 0) / 1000));
  return gaps.length === 1
    ? `1 part of this meeting's recordings is missing, about ${seconds} s.`
    : `${gaps.length} parts of this meeting's recordings are missing, about ${seconds} s in all.`;
}

export interface MeetingData {
  name?: string;
  title?: string;
  notes?: string;
  participants?: string[];
  languages?: string[];
  /** The language the bot transcribes in, as meeting-api last set it. */
  transcription_language?: TranscriptionLanguage;
  // Bot status details (may be populated by Vexa API)
  error?: string;
  error_code?: string;
  status_message?: string;
  failure_reason?: string;
  // Completion details
  completion_reason?: string;
  /** Why a bot did not get in, and whose it is. `reason` tells a platform's refusal from a person's. */
  join_evidence?: { reason?: string; attribution?: string };
  // Status history
  status_transition?: StatusTransition[];
  // The meeting's EVENT time (ISO-8601) — set on planned/calendar-managed rows; the list
  // orders by it (#1222).
  scheduled_at?: string;
  calendar_uid?: string;
  calendar_connection_id?: string;
  calendar_name?: string;
  calendar_sources?: Array<{
    id: string;
    name: string;
    uid: string;
    auto_join: boolean;
    bot_name?: string;
    event?: CalendarEventSnapshot;
  }>;
  /** The planned meeting has no link of its own yet, because another one holds it. Not a failure. */
  auto_join_waiting?: { code: string; message: string };
  attendees?: Array<{
    email?: string;
    name?: string;
    partstat?: string;
  }>;
  [key: string]: unknown;
}

export interface CalendarPropertyValue {
  value: string;
  parameters?: Record<string, string | string[]>;
}

export interface CalendarComponentSnapshot {
  name: string;
  properties: Record<string, CalendarPropertyValue[]>;
  components?: CalendarComponentSnapshot[];
}

export interface CalendarEventSnapshot {
  resolved_start: string;
  calendar: CalendarComponentSnapshot;
  component: CalendarComponentSnapshot;
  series_master?: CalendarComponentSnapshot;
}

export interface TranscriptSegment {
  id: string;
  meeting_id: string;
  start_time: number;
  end_time: number;
  absolute_start_time: string;
  absolute_end_time: string;
  text: string;
  speaker: string;
  language: string;
  completed?: boolean;
  session_uid: string;
  created_at: string;
  updated_at?: string;
  /** Stable segment identity from bot: {session_uid}:{speakerId}:{seq} */
  segment_id?: string;
  /** Which voice inside this meeting, such as "voice:1", when voices were told apart. */
  speaker_key?: string | null;
  /** Where the name came from: the platform, a voice, or a person who named it. */
  speaker_from?: string | null;
}

export interface CreateBotRequest {
  platform: Platform;
  native_meeting_id: string;
  passcode?: string;
  meeting_url?: string;
  bot_name?: string;
  language?: string;
  transcribe_enabled?: boolean;
  authenticated?: boolean;
}

export interface BotConfigUpdate {
  /** A language code, or null for automatic detection. */
  language?: string | null;
  task?: "transcribe" | "translate";
  bot_name?: string;
}

// WebSocket Types
export type WebSocketMessageType =
  | "transcript"
  | "transcript.mutable"
  | "transcript.finalized"
  | "meeting.status"
  | "subscribed"
  | "pong"
  | "error";

export interface WebSocketSubscribeMessage {
  action: "subscribe";
  meetings: Array<{
    platform: Platform;
    native_id: string;
  }>;
}

export interface WebSocketPingMessage {
  action: "ping";
}

// Raw segment from WebSocket (different from stored TranscriptSegment)
export interface WebSocketSegment {
  text: string;
  speaker: string | null;
  language?: string;
  session_uid?: string;
  segment_id?: string;
  completed?: boolean;
  start?: number;
  end_time?: number;
  absolute_start_time: string;
  absolute_end_time: string;
  updated_at?: string;
}

export interface WebSocketTranscriptMessage {
  type: "transcript.mutable" | "transcript.finalized";
  meeting: { id: number };
  payload: {
    segments: WebSocketSegment[];
  };
  ts: string;
}

export interface WebSocketTranscriptBundleMessage {
  type: "transcript";
  meeting: { id: number };
  speaker: string;
  confirmed: WebSocketSegment[];
  pending: WebSocketSegment[];
  ts: string;
}

export interface WebSocketStatusMessage {
  type: "meeting.status";
  meeting: { platform: Platform; native_id: string };
  payload: {
    status: MeetingStatus;
  };
  ts: string;
}

export interface WebSocketSubscribedMessage {
  type: "subscribed";
  meetings: number[];  // Array of meeting IDs
}

export interface WebSocketPongMessage {
  type: "pong";
}

export interface WebSocketErrorMessage {
  type: "error";
  error: string;
  details?: string;
}

// Chat message from the meeting chat (read by the bot)
export interface ChatMessage {
  sender: string;
  text: string;
  timestamp: number;    // Unix ms
  is_from_bot: boolean;
}

export interface WebSocketChatMessage {
  type: "chat.new_message";
  meeting: { id: number };
  payload: ChatMessage;
  ts: string;
}

export type WebSocketIncomingMessage =
  | WebSocketTranscriptMessage
  | WebSocketTranscriptBundleMessage
  | WebSocketStatusMessage
  | WebSocketChatMessage
  | WebSocketSubscribedMessage
  | WebSocketPongMessage
  | WebSocketErrorMessage;

// API Response Types
export interface MeetingsResponse {
  meetings: Meeting[];
}

export interface TranscriptsResponse {
  segments: TranscriptSegment[];
}

// UI Types
export interface SpeakerColor {
  bg: string;
  text: string;
  border: string;
  avatar: string;
}

export const SPEAKER_COLORS: SpeakerColor[] = [
  { bg: "bg-blue-50", text: "text-blue-700", border: "border-blue-200", avatar: "bg-blue-500" },
  { bg: "bg-emerald-50", text: "text-emerald-700", border: "border-emerald-200", avatar: "bg-emerald-500" },
  { bg: "bg-purple-50", text: "text-purple-700", border: "border-purple-200", avatar: "bg-purple-500" },
  { bg: "bg-amber-50", text: "text-amber-700", border: "border-amber-200", avatar: "bg-amber-500" },
  { bg: "bg-rose-50", text: "text-rose-700", border: "border-rose-200", avatar: "bg-rose-500" },
  { bg: "bg-cyan-50", text: "text-cyan-700", border: "border-cyan-200", avatar: "bg-cyan-500" },
  { bg: "bg-indigo-50", text: "text-indigo-700", border: "border-indigo-200", avatar: "bg-indigo-500" },
  { bg: "bg-teal-50", text: "text-teal-700", border: "border-teal-200", avatar: "bg-teal-500" },
];

export function getSpeakerColor(speaker: string, speakerList: string[]): SpeakerColor {
  const index = speakerList.indexOf(speaker);
  if (index === -1) {
    return SPEAKER_COLORS[0];
  }
  return SPEAKER_COLORS[index % SPEAKER_COLORS.length];
}

// Platform display helpers
export const PLATFORM_CONFIG = {
  voice_note: {
    name: "Voice note",
    color: "bg-red-500",
    textColor: "text-red-700",
    bgColor: "bg-red-50",
    icon: "mic",
    placeholder: "",
  },
  google_meet: {
    name: "Google Meet",
    color: "bg-green-500",
    textColor: "text-green-700",
    bgColor: "bg-green-50",
    icon: "video",
    pattern: /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/,
    placeholder: "abc-defg-hij",
  },
  teams: {
    name: "Microsoft Teams",
    color: "bg-blue-600",
    textColor: "text-blue-700",
    bgColor: "bg-blue-50",
    icon: "users",
    pattern: /^\d+$/,
    placeholder: "123456789",
  },
  zoom: {
    name: "Zoom",
    color: "bg-blue-500",
    textColor: "text-blue-600",
    bgColor: "bg-blue-50",
    icon: "video",
    pattern: /^\d{9,11}$/,
    placeholder: "85000000071",
  },
  jitsi: {
    name: "Jitsi Meet",
    color: "bg-blue-500",
    textColor: "text-blue-600",
    bgColor: "bg-blue-50",
    icon: "video",
    pattern: /^.+$/,
    placeholder: "meeting-room",
  },
  nextcloud_talk: {
    name: "Nextcloud Talk",
    color: "bg-blue-500",
    textColor: "text-blue-600",
    bgColor: "bg-blue-50",
    icon: "video",
    placeholder: "abc123xy",
  },
  discord: {
    name: "Discord",
    color: "bg-indigo-500",
    textColor: "text-indigo-600",
    bgColor: "bg-indigo-50",
    icon: "video",
    placeholder: "",
  },
  vexa_call: {
    name: "Vexa call",
    color: "bg-emerald-500",
    textColor: "text-emerald-700",
    bgColor: "bg-emerald-50",
    icon: "video",
    placeholder: "",
  },
  browser_session: {
    name: "Browser",
    color: "bg-gray-500",
    textColor: "text-gray-700",
    bgColor: "bg-gray-50",
    icon: "monitor",
    pattern: /^bs-/,
    placeholder: "",
  },
} as const;

export const MEETING_STATUS_CONFIG: Record<MeetingStatus, { label: string; color: string; bgColor: string }> = {
  idle: { label: "Planned", color: "text-slate-600 dark:text-slate-400", bgColor: "bg-slate-100 dark:bg-slate-900/50" },
  scheduled: { label: "Scheduled", color: "text-blue-600 dark:text-blue-400", bgColor: "bg-blue-100 dark:bg-blue-950/50" },
  queued: { label: "Queued", color: "text-amber-600 dark:text-amber-400", bgColor: "bg-amber-100 dark:bg-amber-950/50" },
  requested: { label: "Requested", color: "text-blue-600 dark:text-blue-400", bgColor: "bg-blue-100 dark:bg-blue-950/50" },
  joining: { label: "Joining", color: "text-blue-600 dark:text-blue-400", bgColor: "bg-blue-100 dark:bg-blue-950/50" },
  awaiting_admission: { label: "Waiting", color: "text-amber-600 dark:text-amber-400", bgColor: "bg-amber-100 dark:bg-amber-950/50" },
  active: { label: "Active", color: "text-green-600 dark:text-green-400", bgColor: "bg-green-100 dark:bg-green-950/50" },
  needs_help: { label: "Needs Help", color: "text-orange-600 dark:text-orange-400", bgColor: "bg-orange-100 dark:bg-orange-950/50" },
  needs_human_help: { label: "Needs Help", color: "text-orange-600 dark:text-orange-400", bgColor: "bg-orange-100 dark:bg-orange-950/50" },
  stopping: { label: "Stopping", color: "text-slate-600 dark:text-slate-400", bgColor: "bg-slate-100 dark:bg-slate-900/50" },
  completed: { label: "Completed", color: "text-green-600 dark:text-green-400", bgColor: "bg-green-100 dark:bg-green-950/50" },
  failed: { label: "Failed", color: "text-red-600 dark:text-red-400", bgColor: "bg-red-100 dark:bg-red-950/50" },
};

// Get detailed status info based on meeting data
export interface DetailedStatusInfo {
  label: string;
  color: string;
  bgColor: string;
  description?: string;
}

/** A bot blocked in the meeting that waits for a person: needs_help, or the name older rows still carry. */
export function needsHelp(status: string | null | undefined): boolean {
  return status === "needs_help" || status === "needs_human_help";
}

/** A bot that is in the meeting or on its way in, and can be stopped. */
export function botIsLive(status: string | null | undefined): boolean {
  return status === "requested" || status === "joining" || status === "awaiting_admission" || status === "active" || needsHelp(status);
}

export function getDetailedStatus(status: MeetingStatus, data?: MeetingData): DetailedStatusInfo {
  const baseConfig = MEETING_STATUS_CONFIG[status];

  // Fallback config in case status is invalid or config is missing
  const fallbackConfig: DetailedStatusInfo = {
    label: "Unknown",
    color: "text-gray-600 dark:text-gray-400",
    bgColor: "bg-gray-100 dark:bg-gray-800/50",
    description: "Unknown status"
  };

  // For completed meetings, check completion reason
  if (status === "completed" && data?.completion_reason) {
    switch (data.completion_reason) {
      case "stopped":
        return {
          label: "Stopped",
          color: "text-gray-600 dark:text-gray-400",
          bgColor: "bg-gray-100 dark:bg-gray-800/50",
          description: "Manually stopped by user",
        };
      case "meeting_ended":
        return {
          label: "Ended",
          color: "text-green-600 dark:text-green-400",
          bgColor: "bg-green-100 dark:bg-green-950/50",
          description: "Meeting ended naturally",
        };
      case "evicted":
        return {
          label: "Left Meeting",
          color: "text-orange-600 dark:text-orange-400",
          bgColor: "bg-orange-100 dark:bg-orange-950/50",
          description: "The bot was removed from the meeting, or lost its access to it",
        };
      case "kicked":
      case "removed":
        return {
          label: "Removed",
          color: "text-orange-600 dark:text-orange-400",
          bgColor: "bg-orange-100 dark:bg-orange-950/50",
          description: "Bot was removed from meeting",
        };
      case "awaiting_admission_rejected":
        return {
          label: "Rejected",
          color: "text-red-600 dark:text-red-400",
          bgColor: "bg-red-100 dark:bg-red-950/50",
          description: "Bot was not admitted to meeting",
        };
      default:
        return {
          ...(baseConfig || fallbackConfig),
          color: "text-green-600 dark:text-green-400",
          bgColor: "bg-green-100 dark:bg-green-950/50",
          description: "Transcription completed"
        };
    }
  }

  // For failed meetings, add description based on error
  if (status === "failed") {
    let description = "Transcription failed";
    if (data?.join_evidence?.reason === "platform_join_refused" || data?.completion_reason === "platform_join_refused") {
      description = "The platform refused the bot; nobody in the meeting was asked to let it in";
    } else if (data?.completion_reason === "awaiting_admission_rejected") {
      description = "Bot was not admitted to meeting";
    }
    if (data?.error_code) {
      switch (data.error_code.toLowerCase()) {
        case "admission_timeout":
        case "not_admitted":
          description = "Bot was not admitted to meeting";
          break;
        case "meeting_ended":
          description = "Meeting ended before bot could join";
          break;
        case "connection_failed":
          description = "Failed to connect to meeting";
          break;
      }
    }
    return {
      label: "Failed",
      color: "text-red-600 dark:text-red-400",
      bgColor: "bg-red-100 dark:bg-red-950/50",
      description
    };
  }

  // For escalated meetings
  if (needsHelp(status)) {
    return {
      label: "Needs Help",
      color: "text-orange-600 dark:text-orange-400",
      bgColor: "bg-orange-100 dark:bg-orange-950/50",
      description: data?.escalation_reason as string || "Bot is blocked and needs human intervention"
    };
  }

  // For active meetings
  if (status === "active") {
    return {
      label: "Active",
      color: "text-green-600 dark:text-green-400",
      bgColor: "bg-green-100 dark:bg-green-950/50",
      description: "Recording in progress"
    };
  }

  // For joining states
  if (status === "joining") {
    return {
      label: "Joining",
      color: "text-blue-600 dark:text-blue-400",
      bgColor: "bg-blue-100 dark:bg-blue-950/50",
      description: "Connecting to meeting"
    };
  }

  if (status === "awaiting_admission") {
    return {
      label: "Waiting",
      color: "text-amber-600 dark:text-amber-400",
      bgColor: "bg-amber-100 dark:bg-amber-950/50",
      description: "Waiting in lobby"
    };
  }

  if (status === "requested") {
    return {
      label: "Requested",
      color: "text-blue-600 dark:text-blue-400",
      bgColor: "bg-blue-100 dark:bg-blue-950/50",
      description: "Starting bot"
    };
  }

  // Return baseConfig if it exists, otherwise fallback
  return baseConfig || fallbackConfig;
}

// Languages supported by Whisper
export const SUPPORTED_LANGUAGES = [
  { code: "auto", name: "Auto-detect" },
  { code: "en", name: "English" },
  { code: "fr", name: "French" },
  { code: "de", name: "German" },
  { code: "es", name: "Spanish" },
  { code: "it", name: "Italian" },
  { code: "pt", name: "Portuguese" },
  { code: "nl", name: "Dutch" },
  { code: "pl", name: "Polish" },
  { code: "ru", name: "Russian" },
  { code: "zh", name: "Chinese" },
  { code: "ja", name: "Japanese" },
  { code: "ko", name: "Korean" },
  { code: "ar", name: "Arabic" },
  { code: "hi", name: "Hindi" },
  { code: "tr", name: "Turkish" },
  { code: "vi", name: "Vietnamese" },
  { code: "th", name: "Thai" },
  { code: "sv", name: "Swedish" },
  { code: "da", name: "Danish" },
  { code: "fi", name: "Finnish" },
  { code: "no", name: "Norwegian" },
] as const;

// ==========================================
// Recording Types (from meeting.data.recordings)
// ==========================================

export type RecordingStatus = "in_progress" | "uploading" | "completed" | "failed";
export type RecordingSource = "bot" | "upload" | "url";
export type MediaFileType = "audio" | "video" | "screenshot";

export interface RecordingMediaFile {
  id: number;
  type: MediaFileType;
  format: string; // wav, webm, opus, mp3, etc.
  storage_path: string;
  storage_backend: "minio" | "s3" | "local" | "azure" | "gcs";
  file_size_bytes: number | null;
  duration_seconds: number | null;
  finalized_by?: string | null; // "recording_finalizer.master" when master
  is_final?: boolean;
  metadata?: Record<string, unknown>;
  created_at: string;
}

// v0.10.6.1 - canonical playback routes. Producer writes; consumer reads.
// Null sub-field means no master for that type yet.
export interface RecordingPlaybackUrl {
  audio: string | null; // stable route, e.g. /recordings/<id>/master?type=audio
  video: string | null;
}

/** A stretch missing from a recording, in ms from its start. */
export interface RecordingGap {
  start_ms: number;
  end_ms: number;
  reason: string;
}

export interface RecordingData {
  id: number;
  meeting_id: number;
  user_id: number;
  session_uid: string;
  source: RecordingSource;
  status: RecordingStatus;
  created_at: string;
  completed_at: string | null;
  media_files: RecordingMediaFile[]; // deprecated in v0.10.6.1; removed in v0.10.7
  playback_url?: RecordingPlaybackUrl | null; // v0.10.6.1 canonical
  /** Set when parts of the recording are missing; `gaps` says which. */
  incomplete?: boolean;
  gaps?: RecordingGap[];
}

// ==========================================
// Admin API Types
// ==========================================

export interface VexaUser {
  id: string;
  email: string;
  name: string;
  image_url?: string;
  max_concurrent_bots: number;
  data?: Record<string, unknown>;
  created_at: string;
}

/** A key as admin-api lists it: what it is, never its value, which is shown once when it is made. */
export interface AdminKey {
  id: number;
  user_id: number;
  scopes: string[];
  name: string | null;
  created_at: string | null;
  last_used_at: string | null;
  expires_at: string | null;
  /** The key of a signed-in browser, not one the person made. */
  sign_in: boolean;
}

export interface CreateUserRequest {
  email: string;
  name?: string;
  max_concurrent_bots?: number;
}

export interface UpdateUserRequest {
  name?: string;
  max_concurrent_bots?: number;
  image_url?: string;
  data?: Record<string, unknown>;
}

export interface UsersListResponse {
  users: VexaUser[];
  total: number;
  skip: number;
  limit: number;
}

export interface CreateTokenResponse {
  id: string;
  token: string; // Save immediately - cannot be retrieved later!
  user_id: string;
  created_at: string;
}
