// Orders the list of meetings exactly as the server does, and leaves deleted ones out.
import { format } from "date-fns";
import { parseUTCTimestamp } from "@/lib/utils";
import type { Meeting, Platform } from "@/types/vexa";

export const MEETINGS_PAGE_SIZE = 50;

export interface RawMeeting {
  id: number;
  user_id?: number;
  platform: Platform;
  native_meeting_id: string;
  constructed_meeting_url?: string;
  status: string;
  start_time: string | null;
  end_time: string | null;
  bot_container_id: string | null;
  data: Record<string, unknown>;
  created_at: string;
  updated_at?: string;
}

export type InitialMeetingsPage = {
  state: "ready" | "subscription_required" | "fallback";
  meetings: Meeting[];
  hasMore: boolean;
};

export function mapRawMeeting(raw: RawMeeting): Meeting {
  return {
    id: raw.id.toString(),
    platform: raw.platform,
    platform_specific_id: raw.native_meeting_id,
    status: raw.status as Meeting["status"],
    start_time: raw.start_time,
    end_time: raw.end_time,
    bot_container_id: raw.bot_container_id,
    data: raw.data as Meeting["data"],
    created_at: raw.created_at,
    updated_at: raw.updated_at,
  };
}

/** What a meeting is called. A voice note has no address that says anything, so it goes by its time. */
export function meetingTitle({ data, platform, platform_specific_id, start_time, created_at }: Meeting): string {
  const given = data?.name || data?.title;
  if (given) return given;
  const time = start_time || created_at;
  return platform === "voice_note" && time ? `Voice note, ${format(parseUTCTimestamp(time), "MMM d, HH:mm")}` : platform_specific_id;
}

// The room of a call made inside Vexa while it runs; null for any other meeting, a planned row with no
// native id among them.
export function liveCallRoom(meeting: Meeting): string | null {
  const room = meeting.platform_specific_id;
  return meeting.platform === "vexa_call" && meeting.status === "active" && room?.startsWith("call-") ? room : null;
}

export function isHiddenDeletedMeeting(meeting: Meeting): boolean {
  return meeting.data?.redacted === true || !meeting.platform_specific_id;
}

// #1222: the list orders by MEETING EVENT time with non-terminal rows pinned first — the exact
// key the server emits (meeting-api list_meetings: status-pin DESC, COALESCE(data.scheduled_at,
// start_time, created_at) DESC, id DESC). A calendar-managed row is created at IMPORT time, so
// the old created_at sort buried a meeting that was live right now under every row created since
// the import. The client sort must match or pagination merges re-shuffle the server's pages.
const PINNED_STATUSES = new Set<Meeting["status"]>([
  "scheduled", "requested", "joining", "awaiting_admission", "active", "stopping",
]);

/** The ISO forms the server reads: a date and a time joined by `T` or a space, then `Z`, an
 *  offset as `+HH`, `+HHMM` or `+HH:MM`, or nothing, which means UTC. A date alone is UTC. */
const TIMED = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(?:([zZ])|([+-]\d{2})(?::?(\d{2}))?)?$/;

function utcTime(value: string): number {
  const timed = TIMED.exec(value.trim());
  if (!timed) return Date.parse(value);
  const [, date, time, z, offsetHours, offsetMinutes] = timed;
  const zone = z ? "Z" : offsetHours ? `${offsetHours}:${offsetMinutes ?? "00"}` : "Z";
  return Date.parse(`${date}T${time}${zone}`);
}

function eventTime(meeting: Meeting): number {
  const scheduled = typeof meeting.data?.scheduled_at === "string"
    ? utcTime(meeting.data.scheduled_at) : NaN;
  if (!Number.isNaN(scheduled)) return scheduled;
  const start = meeting.start_time ? utcTime(meeting.start_time) : NaN;
  if (!Number.isNaN(start)) return start;
  const created = utcTime(meeting.created_at);
  return Number.isNaN(created) ? 0 : created;
}

export function compareMeetingsListOrder(a: Meeting, b: Meeting): number {
  const pin = Number(PINNED_STATUSES.has(b.status)) - Number(PINNED_STATUSES.has(a.status));
  if (pin !== 0) return pin;
  const time = eventTime(b) - eventTime(a);
  if (time !== 0) return time;
  return (Number(b.id) || 0) - (Number(a.id) || 0);
}

export function prepareMeetingPage(
  rawMeetings: RawMeeting[],
  hasMore: boolean,
): Pick<InitialMeetingsPage, "meetings" | "hasMore"> {
  const meetings = rawMeetings
    .map(mapRawMeeting)
    .filter((meeting) => !isHiddenDeletedMeeting(meeting));
  meetings.sort(compareMeetingsListOrder);
  return { meetings, hasMore };
}
