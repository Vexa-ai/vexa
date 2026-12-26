// Calls to Vexa's API, with readable errors.
import { withBasePath } from "@/lib/base-path";
import type {
  Meeting,
  TranscriptSegment,
  CreateBotRequest,
  BotConfigUpdate,
  Platform,
  RecordingData,
} from "@/types/vexa";
import { type RawMeeting, mapRawMeeting } from "@/lib/meeting-list";
import { useAuthStore } from "@/stores/auth-store";

/** Names the one meeting row a call by (platform, native id) is for; a link can hold several. */
function meetingQuery(meetingId: string): string {
  return `?meeting_id=${encodeURIComponent(meetingId)}`;
}

interface TranscribeResult {
  meeting_id: number;
  segments_stored: number;
  language: string | null;
}

/** Sound that arrived and was never written down. Known when the meeting has ended. */
export interface TranscriptGap {
  absolute_start_time?: string | null;
  absolute_end_time?: string | null;
}

class VexaAPIError extends Error {
  constructor(
    message: string,
    public status: number,
    public details?: unknown
  ) {
    super(message);
    this.name = "VexaAPIError";
  }
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    // The key this browser signed in with may have been deleted or have ended. Ask the server; if it
    // has, the auth provider opens the sign-in page instead of leaving an error on every screen.
    if (response.status === 401) void useAuthStore.getState().checkAuth();
    const errorText = await response.text();
    let details: unknown;
    let errorMessage = `API request failed: ${response.statusText}`;

    try {
      details = JSON.parse(errorText);
      // Extract error message from common API error formats
      if (typeof details === "object" && details !== null) {
        const errorObj = details as Record<string, unknown>;
        // FastAPI style: { "detail": "error message" }
        if (typeof errorObj.detail === "string") {
          errorMessage = errorObj.detail;
        }
        // A typed refusal: { "detail": { "reason": "...", "message": "..." } }
        else if (typeof (errorObj.detail as { message?: unknown } | null)?.message === "string") {
          errorMessage = (errorObj.detail as { message: string }).message;
        }
        // Alternative: { "error": "error message" }
        else if (typeof errorObj.error === "string") {
          errorMessage = errorObj.error;
        }
        // Alternative: { "message": "error message" }
        else if (typeof errorObj.message === "string") {
          errorMessage = errorObj.message;
        }
      }
    } catch {
      details = errorText;
      if (errorText) {
        errorMessage = errorText;
      }
    }

    throw new VexaAPIError(errorMessage, response.status, details);
  }
  return response.json();
}

export const vexaAPI = {
  // Meetings
  async getMeetings(params?: {
    limit?: number;
    offset?: number;
    search?: string;
    status?: string;
    platform?: string;
    exclude_planned?: boolean;
  }): Promise<{ meetings: Meeting[]; has_more: boolean }> {
    const query = new URLSearchParams();
    if (params?.limit) query.set("limit", String(params.limit));
    if (params?.offset) query.set("offset", String(params.offset));
    if (params?.search) query.set("search", params.search);
    if (params?.status) query.set("status", params.status);
    if (params?.platform) query.set("platform", params.platform);
    if (params?.exclude_planned) query.set("exclude_planned", "true");
    const qs = query.toString();
    const response = await fetch(withBasePath(`/api/vexa/meetings${qs ? `?${qs}` : ""}`));
    const data = await handleResponse<{ meetings: RawMeeting[]; has_more?: boolean }>(response);
    return {
      meetings: (data.meetings || []).map(mapRawMeeting),
      has_more: data.has_more ?? false,
    };
  },

  async getMeeting(id: string): Promise<Meeting> {
    const response = await fetch(withBasePath(`/api/vexa/meetings/${id}`));
    const raw = await handleResponse<RawMeeting>(response);
    return mapRawMeeting(raw);
  },

  // Transcripts
  async getTranscripts(
    platform: Platform,
    nativeId: string,
    meetingId?: string
  ): Promise<TranscriptSegment[]> {
    const result = await this.getMeetingWithTranscripts(platform, nativeId, meetingId);
    return result.segments;
  },

  // Get meeting info with transcripts - returns full meeting data from transcripts endpoint
  async getMeetingWithTranscripts(
    platform: Platform,
    nativeId: string,
    meetingId?: string,
    withGaps = false
  ): Promise<{ meeting: Meeting; segments: TranscriptSegment[]; recordings: RecordingData[]; gaps: TranscriptGap[] }> {
    const transcriptPath = (meetingId
      ? `/api/vexa/transcripts/by-id/${encodeURIComponent(meetingId)}`
      : `/api/vexa/transcripts/${platform}/${nativeId}`) + (withGaps ? "?include_gaps=true" : "");
    const response = await fetch(withBasePath(transcriptPath));
    interface RawSegment {
      start: number;
      end: number;
      text: string;
      speaker: string | null;
      language: string;
      absolute_start_time: string;
      absolute_end_time: string;
      created_at: string;
      segment_id?: string | null;
      speaker_key?: string | null;
      speaker_from?: string | null;
    }
    interface RawTranscriptResponse {
      id: number;
      platform: Platform;
      native_meeting_id: string;
      constructed_meeting_url?: string;
      status: string;
      start_time: string | null;
      end_time: string | null;
      data?: Record<string, unknown>;
      error?: string;
      error_code?: string;
      failure_reason?: string;
      segments: RawSegment[];
      recordings?: RecordingData[];
      gaps?: TranscriptGap[];
    }
    const data = await handleResponse<RawTranscriptResponse>(response);

    // Map to Meeting type
    const meeting: Meeting = {
      id: data.id.toString(),
      platform: data.platform,
      platform_specific_id: data.native_meeting_id,
      status: data.status as Meeting["status"],
      start_time: data.start_time,
      end_time: data.end_time,
      bot_container_id: null,
      data: {
        ...(data.data || {}),
        error: data.error,
        error_code: data.error_code,
        failure_reason: data.failure_reason,
      } as Meeting["data"],
      created_at: data.start_time || "",
    };

    // Map segments
    const segments: TranscriptSegment[] = (data.segments || []).map((seg, index) => ({
      id: seg.segment_id || `${index}`,
      meeting_id: nativeId,
      start_time: seg.start,
      end_time: seg.end,
      absolute_start_time: seg.absolute_start_time,
      absolute_end_time: seg.absolute_end_time,
      text: seg.text,
      speaker: seg.speaker || "",
      language: seg.language,
      completed: true,
      session_uid: "",
      created_at: seg.created_at,
      segment_id: seg.segment_id || undefined,
      speaker_key: seg.speaker_key ?? null,
      speaker_from: seg.speaker_from ?? null,
    }));

    // Extract recordings from response (populated from meeting.data.recordings by backend)
    const recordings: RecordingData[] = data.recordings || [];

    return { meeting, segments, recordings, gaps: data.gaps || [] };
  },

  // Create short-lived public transcript URL (for ChatGPT "Read from URL")
  // Bots
  async createBot(request: CreateBotRequest): Promise<Meeting> {
    const response = await fetch(withBasePath("/api/vexa/bots"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    const raw = await handleResponse<RawMeeting>(response);
    return mapRawMeeting(raw);
  },

  /** Starts a meeting with nothing to join: its sound comes over the note's own socket. */
  async createVoiceNote(speakerName: string): Promise<Meeting> {
    const response = await fetch(withBasePath("/api/vexa/bots"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ platform: "voice_note", speaker_name: speakerName }),
    });
    return mapRawMeeting(await handleResponse<RawMeeting>(response));
  },

  async stopBot(platform: Platform, nativeId: string): Promise<void> {
    const response = await fetch(withBasePath(`/api/vexa/bots/${platform}/${nativeId}`), {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new VexaAPIError(
        "Failed to stop bot",
        response.status,
        await response.text()
      );
    }
  },

  async updateBotConfig(
    platform: Platform,
    nativeId: string,
    config: BotConfigUpdate
  ): Promise<void> {
    const response = await fetch(withBasePath(`/api/vexa/bots/${platform}/${nativeId}/config`), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    });
    if (!response.ok) {
      const errorText = await response.text();
      let message = "Failed to update bot config";
      try {
        const parsed = JSON.parse(errorText) as Record<string, unknown>;
        if (typeof parsed.detail === "string") message = parsed.detail;
        else if (typeof parsed.error === "string") message = parsed.error;
        else if (typeof parsed.message === "string") message = parsed.message;
      } catch {
        if (errorText) message = errorText;
      }
      throw new VexaAPIError(message, response.status, errorText);
    }
  },

  // Bot status - check if bots are actually running
  async getBotStatus(): Promise<{ running_bots: Array<{ container_id: string; meeting_id: number; platform: string; native_meeting_id: string }> }> {
    const response = await fetch(withBasePath("/api/vexa/bots/status"));
    return handleResponse<{ running_bots: Array<{ container_id: string; meeting_id: number; platform: string; native_meeting_id: string }> }>(response);
  },

  // Check if a specific bot is running
  async isBotRunning(platform: Platform, nativeId: string): Promise<boolean> {
    try {
      const status = await this.getBotStatus();
      return status.running_bots.some(
        (bot) => bot.platform === platform && bot.native_meeting_id === nativeId
      );
    } catch {
      return false;
    }
  },

  // Write the person's own description of a meeting. The API stores a title on a row in any
  // status (POST /meetings/{id}/annotate); notes, participants and languages have no route that
  // stores them, so asking for one is refused here rather than sent to be refused there.
  async updateMeetingData(
    _platform: Platform,
    _nativeId: string,
    meetingId: string,
    data: {
      name?: string;
      notes?: string;
      participants?: string[];
      languages?: string[];
    }
  ): Promise<Meeting> {
    const unstored = (["notes", "participants", "languages"] as const).filter((k) => data[k] !== undefined);
    if (unstored.length > 0) {
      throw new VexaAPIError(`The meeting's ${unstored.join(", ")} cannot be saved: only its title can.`, 422);
    }
    if (data.name === undefined) throw new VexaAPIError("Nothing to save.", 422);
    const response = await fetch(withBasePath(`/api/vexa/meetings/${encodeURIComponent(meetingId)}/annotate`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: data.name }),
    });
    const raw = await handleResponse<RawMeeting>(response);
    return mapRawMeeting(raw);
  },

  /** False when Vexa will delete it later, once the bot has left. */
  async deleteMeeting(platform: Platform, nativeId: string, meetingId: string): Promise<boolean> {
    const response = await fetch(withBasePath(`/api/vexa/meetings/${platform}/${nativeId}${meetingQuery(meetingId)}`), {
      method: "DELETE",
    });
    if (!response.ok) {
      const errorText = await response.text();
      let message = "Failed to delete meeting";
      try {
        const parsed = JSON.parse(errorText) as Record<string, unknown>;
        if (typeof parsed.detail === "string") message = parsed.detail;
        else if (typeof parsed.error === "string") message = parsed.error;
        else if (typeof parsed.message === "string") message = parsed.message;
      } catch {
        if (errorText) message = errorText;
      }
      throw new VexaAPIError(message, response.status, errorText);
    }
    return response.status !== 202;
  },

  // The bot speaks text in the meeting, and stops speaking
  async speak(platform: Platform, nativeId: string, text: string, voice: string): Promise<void> {
    const response = await fetch(withBasePath(`/api/vexa/bots/${platform}/${nativeId}/speak`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice }),
    });
    // A refusal throws with the server's own reason.
    if (!response.ok) await handleResponse<unknown>(response);
  },

  async stopSpeaking(platform: Platform, nativeId: string): Promise<void> {
    const response = await fetch(withBasePath(`/api/vexa/bots/${platform}/${nativeId}/speak`), { method: "DELETE" });
    // A refusal throws with the server's own reason.
    if (!response.ok) await handleResponse<unknown>(response);
  },

  // Chat messages captured by the bot from the meeting chat
  async getChatMessages(
    platform: Platform,
    nativeId: string,
    meetingId: string
  ): Promise<{ messages: Array<{ sender: string; text: string; timestamp: number; is_from_bot: boolean }>; meeting_id: number }> {
    const response = await fetch(withBasePath(`/api/vexa/bots/${platform}/${nativeId}/chat${meetingQuery(meetingId)}`));
    return handleResponse(response);
  },

  // /download returns a 1-hour presigned URL to <prefix>/master.{webm|wav},
  // built server-side by recording_finalizer at bot_exit_callback. The
  // browser streams directly from object storage with native HTTP Range — no
  // in-process proxying through meeting-api.
  //
  // JSON shape: { url: string, download_url?: string, filename: string,
  //   content_type: string, file_size_bytes: number, expires_in: number }.
  // `download_url` is a back-compat alias of `url`.
  //
  // 404 from /download means the master doesn't exist yet (meeting still
  // in progress, or finalizer crashed). The caller then falls back to /raw,
  // the in-process proxy, so the dashboard still renders the recording; it is
  // the one fallback in this code path.
  async getRecordingAudioStreamUrl(
    recordingId: number,
    mediaFileId: number
  ): Promise<string> {
    try {
      const response = await fetch(
        withBasePath(`/api/vexa/recordings/${recordingId}/media/${mediaFileId}/download`)
      );
      if (response.ok) {
        const data = (await response.json()) as { url?: string; download_url?: string };
        const presigned = data.url || data.download_url || "";
        // Local-storage backend returns a relative `/raw` path; absolute
        // (https://...) URLs go straight to MinIO.
        if (presigned && /^https?:\/\//.test(presigned)) {
          return presigned;
        }
        if (presigned) {
          return withBasePath(`/api/vexa${presigned}`);
        }
      }
      // 404 / non-OK / empty body → fall through to /raw fallback below.
    } catch {
      // Network error → fall through to /raw fallback below.
    }
    // fallback: master may not exist if finalizer crashed; /raw streams chunks (tested in BOT_KILL_RECORDING_PLAYABLE_*) — kept until Pack U master_ready flag exists
    return withBasePath(
      `/api/vexa/recordings/${recordingId}/media/${mediaFileId}/raw`
    );
  },

  // Sibling for video: the /download endpoint serves both audio + video
  // (content_type derived from media_file format).
  async getRecordingVideoStreamUrl(
    recordingId: number,
    mediaFileId: number
  ): Promise<string> {
    return this.getRecordingAudioStreamUrl(recordingId, mediaFileId);
  },

  // v0.10.6.1 canonical playback path. Dashboard reads
  // recording.playback_url.{audio,video} and asks the backend to resolve the
  // stable master route to a stream URL. A 404 means the master is not ready
  // yet; callers render an explicit finalizing state instead of falling back
  // to the first chunk.
  async getRecordingMasterStreamUrl(
    recordingId: number,
    type: "audio" | "video"
  ): Promise<{ url: string; duration_seconds: number | null } | null> {
    const response = await fetch(
      withBasePath(`/api/vexa/recordings/${recordingId}/master?type=${type}`)
    );
    if (response.status === 404) {
      return null;
    }
    if (!response.ok) {
      throw new Error(
        `getRecordingMasterStreamUrl(${recordingId}, ${type}) failed: HTTP ${response.status}`
      );
    }
    const data = (await response.json()) as {
      url?: string;
      download_url?: string;
      raw_url?: string;
      duration_seconds?: number | null;
    };
    if (!(data.raw_url || data.url || data.download_url)) {
      throw new Error(
        `getRecordingMasterStreamUrl(${recordingId}, ${type}) response had no url`
      );
    }
    const mediaUrl = data.raw_url || data.url || data.download_url || "";
    return {
      url: /^https?:\/\//.test(mediaUrl) ? mediaUrl : withBasePath(`/api/vexa${mediaUrl}`),
      duration_seconds: data.duration_seconds ?? null,
    };
  },

  // Legacy synchronous helpers — return the /raw proxy URL directly.
  // Kept for callers that can't await (e.g. JSX `src=` on first paint).
  // New code should prefer getRecordingAudioStreamUrl (presigned URL +
  // direct browser-to-MinIO streaming).
  getRecordingAudioUrl(recordingId: number, mediaFileId: number): string {
    return withBasePath(`/api/vexa/recordings/${recordingId}/media/${mediaFileId}/raw`);
  },

  getRecordingVideoUrl(recordingId: number, mediaFileId: number): string {
    return withBasePath(`/api/vexa/recordings/${recordingId}/media/${mediaFileId}/raw`);
  },

  // Transcribe a recorded meeting (deferred transcription)
  async transcribeMeeting(
    meetingId: string | number,
    language?: string,
    replace = false
  ): Promise<TranscribeResult> {
    const body: Record<string, string | boolean> = {};
    if (language) body.language = language;
    if (replace) body.replace = true;
    const response = await fetch(withBasePath(`/api/vexa/meetings/${meetingId}/transcribe`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return handleResponse<TranscribeResult>(response);
  },

  // Put back the transcript that a second transcription replaced.
  async restoreTranscript(meetingId: string): Promise<void> {
    const response = await fetch(withBasePath(`/api/vexa/meetings/${meetingId}/transcribe`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ restore: true }),
    });
    await handleResponse<unknown>(response);
  },

  // Connection test
  async testConnection(): Promise<{ success: boolean; error?: string }> {
    try {
      const response = await fetch(withBasePath("/api/vexa/meetings"));
      if (response.ok) {
        return { success: true };
      }
      return { success: false, error: `HTTP ${response.status}: ${response.statusText}` };
    } catch (error) {
      return { success: false, error: (error as Error).message };
    }
  },
};

export { VexaAPIError };
