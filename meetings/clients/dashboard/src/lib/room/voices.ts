/**
 * The room page's side of room-voices.v1 (docs/room-voices.md): the person's switch, and the voices
 * told apart after a note ended. The page keeps no voice data: it shows labels and sends names.
 */
import { VexaAPIError } from "@/lib/api";
import { withBasePath } from "@/lib/base-path";
import type { TranscriptSegment } from "@/types/vexa";

/** The confirmation text the switch names. A new text is a new value, and the old one counts as off. */
export const IN_PERSON = "in-person.v1";
export const CONFIRMATION = [
  "I will tell everyone in the room, before I start, that Vexa writes down what is said and tells the voices apart for this recording only, and I will record only when they have agreed.",
  "I will not use it for people in Illinois, Texas or Colorado.",
];

export type VoicesState = "working" | "done" | "failed" | "withdrawn";
export interface Voices { state: VoicesState; names: Record<string, string> }

export const MAX_NAME = 64;

async function ask<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(withBasePath(path), init);
  const text = await response.text();
  if (!response.ok) {
    let message = `Vexa answered ${response.status}`;
    try {
      const body = JSON.parse(text) as { detail?: unknown; error?: unknown };
      if (typeof body.detail === "string") message = body.detail;
      else if (typeof body.error === "string") message = body.error;
    } catch { /* not JSON */ }
    throw new VexaAPIError(message, response.status, text);
  }
  return (text ? JSON.parse(text) : {}) as T;
}

/** Whether this person switched recording a room on, with the text the page shows now. */
export async function readSwitch(): Promise<boolean> {
  const { settings } = await ask<{ settings?: Record<string, unknown> }>("/api/vexa/user/settings");
  return settings?.in_person === IN_PERSON;
}

export async function setSwitch(on: boolean): Promise<boolean> {
  const { settings } = await ask<{ settings?: Record<string, unknown> }>("/api/vexa/user/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ setting: "in_person", value: on ? IN_PERSON : "" }),
  });
  return settings?.in_person === IN_PERSON;
}

/** `meeting.data.voices`, or null when voices were not asked for. */
export function voicesOf(data: unknown): Voices | null {
  const raw = (data as { voices?: unknown } | null | undefined)?.voices as Partial<Voices> | undefined;
  if (!raw || typeof raw !== "object") return null;
  const states: VoicesState[] = ["working", "done", "failed", "withdrawn"];
  if (!states.includes(raw.state as VoicesState)) return null;
  const names: Record<string, string> = {};
  for (const [n, name] of Object.entries(raw.names ?? {})) if (typeof name === "string" && name.trim()) names[n] = name.trim();
  return { state: raw.state as VoicesState, names };
}

/** The voice number of a line, "both" for two at once, or null when the line has no voice. */
export function voiceOf(line: Pick<TranscriptSegment, "speaker_key">): string | null {
  const match = /^voice:(\d+|both)$/.exec(line.speaker_key ?? "");
  return match ? match[1] : null;
}

/** What the page shows beside a line: the given name, else «Voice N». */
export function labelOf(line: Pick<TranscriptSegment, "speaker_key">, voices: Voices | null): string | null {
  const n = voiceOf(line);
  if (!n || voices?.state !== "done") return null;
  if (n === "both") return "Two at once";
  return voices.names[n] ?? `Voice ${n}`;
}

/** The voices of a note in the order they first speak. */
export function voiceNumbers(lines: Pick<TranscriptSegment, "speaker_key">[]): string[] {
  const seen: string[] = [];
  for (const line of lines) {
    const n = voiceOf(line);
    if (n && n !== "both" && !seen.includes(n)) seen.push(n);
  }
  return seen;
}

/** A name for this note's voice only; null or blank goes back to «Voice N». */
export function cleanName(name: string | null): string | null {
  const trimmed = (name ?? "").trim().slice(0, MAX_NAME);
  return trimmed || null;
}

const where = (nativeId: string, meetingId: string) =>
  `/api/vexa/meetings/voice_note/${encodeURIComponent(nativeId)}/voices`;
const which = (meetingId: string) => `?meeting_id=${encodeURIComponent(meetingId)}`;

export async function renameVoice(nativeId: string, meetingId: string, n: string, name: string | null): Promise<Voices | null> {
  const body = await ask<{ voices?: unknown }>(`${where(nativeId, meetingId)}/${encodeURIComponent(n)}${which(meetingId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: cleanName(name) }),
  });
  return voicesOf(body);
}

/** Someone said no: the labels of this note are removed, and it is never told apart again. */
export async function withdrawVoices(nativeId: string, meetingId: string): Promise<void> {
  await ask(`${where(nativeId, meetingId)}${which(meetingId)}`, { method: "DELETE" });
}
