/**
 * The room page's side of the voices of a recording (docs/room-voices.md): the person's switch, and the lines of an
 * ended part told apart as «Voice 1», «Voice 2». The page keeps no voice data: it asks for labels, shows them on the
 * lines, and sends names.
 */
import { VexaAPIError } from "@/lib/api";
import { withBasePath } from "@/lib/base-path";
import type { TranscriptSegment } from "@/types/vexa";

/** The person setting's value: switched on with the confirmation below. A new text is a new value. */
export const IN_PERSON = "in-person.v1";
export const CONFIRMATION = [
  "I will tell everyone in the room, before I start, that Vexa writes down what is said and tells the voices apart for this recording only, and I will record only when they have agreed.",
  "I will not use it for people in Illinois, Texas or Colorado.",
];
export const MAX_NAME = 64;

let switchedOn = false;
/** The switch as last read or set in this tab. */
export const switchIsOn = () => switchedOn;

async function ask<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(withBasePath(path), init);
  const text = await response.text();
  if (!response.ok) {
    let message = `Vexa answered ${response.status}`;
    let reason: string | undefined;
    try {
      const body = JSON.parse(text) as { detail?: unknown; error?: unknown };
      const detail = body.detail as { reason?: string; message?: string } | string | undefined;
      if (typeof detail === "string") message = detail;
      else if (detail && typeof detail === "object") { reason = detail.reason; if (detail.message) message = detail.message; }
      else if (typeof body.error === "string") message = body.error;
    } catch { /* not JSON */ }
    throw Object.assign(new VexaAPIError(message, response.status, text), { reason });
  }
  return (text ? JSON.parse(text) : {}) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

/** Whether this person switched recording a room on, with the text the page shows now. */
export async function readSwitch(): Promise<boolean> {
  const { settings } = await ask<{ settings?: Record<string, unknown> }>("/api/vexa/user/settings");
  return (switchedOn = settings?.in_person === IN_PERSON);
}

export async function setSwitch(on: boolean): Promise<boolean> {
  const { settings } = await ask<{ settings?: Record<string, unknown> }>(
    "/api/vexa/user/settings", json("PUT", { setting: "in_person", value: on ? IN_PERSON : "" }));
  return (switchedOn = settings?.in_person === IN_PERSON);
}

/** What the page shows about the voices of one part. */
export type Voices =
  | { state: "working" }
  | { state: "done"; count: number; names: Record<string, string> }
  | { state: "none"; why: string };

/** A part of a recording: its meeting id and its note's id. */
type Part = { id: string; nativeId: string };

const where = ({ nativeId }: Part) =>
  `/api/vexa/meetings/voice_note/${encodeURIComponent(nativeId)}/voices`;
const query = ({ id }: Part) => `?meeting_id=${encodeURIComponent(id)}`;

/** Answers that mean «not yet»: the part is still being finished, or Vexa is already telling it apart. */
const NOT_YET = new Set(["not_completed", "already_running", "busy", "changed"]);
/** Answers that mean voices are not on here: the page says nothing about voices. */
const QUIET = new Set(["switch_off", "voices_off", "no_segments", "not_one_microphone"]);
const TRIES = 10;
const AGAIN_MS = 3_000;

/** Asks Vexa to tell the voices of an ended part apart. The answer comes when the lines are labelled. */
export async function tellVoicesApart(part: Part, wait = (ms: number) => new Promise((r) => setTimeout(r, ms))): Promise<Voices> {
  for (let left = TRIES; ; left--) {
    try {
      const { voices } = await ask<{ voices?: number }>(where(part) + query(part), { method: "POST" });
      return { state: "done", count: Math.max(0, Number(voices) || 0), names: {} };
    } catch (error) {
      const { status, reason } = error as VexaAPIError & { reason?: string };
      if (reason && NOT_YET.has(reason)) {
        if (left > 1) { await wait(AGAIN_MS); continue; }
        return { state: "none", why: "Vexa is still telling the voices apart: open this recording again in a minute." };
      }
      if (status === 403 || status === 404) return { state: "none", why: "" };
      if (reason && QUIET.has(reason)) return { state: "none", why: "" };
      if (reason === "off_when_recorded") return { state: "none", why: "Voices are not told apart: this part was recorded while recording a room was off." };
      if (reason === "withdrawn") return { state: "none", why: "Someone said no: voices are not told apart in this recording." };
      if (reason === "not_kept") return { state: "none", why: "Voices could not be told apart: the sound of this part is not kept." };
      return { state: "none", why: "The voices could not be told apart this time." };
    }
  }
}

/** «Voice 1», «Voice 1 and Voice 2», or a name given in this view. */
const VOICE = /^Voice \d+( and Voice \d+)*$/;

/** What the page shows beside a line once the voices are told apart; null when the line has none. */
export function labelOf(line: { speaker?: TranscriptSegment["speaker"] | null }, voices: Voices | null): string | null {
  if (voices?.state !== "done" || !line.speaker) return null;
  if (VOICE.test(line.speaker) || Object.values(voices.names).includes(line.speaker)) return line.speaker;
  return null;
}

/** A name for this part's voice only; blank goes back to «Voice N». */
export function cleanName(name: string | null): string | null {
  const trimmed = (name ?? "").trim().slice(0, MAX_NAME);
  return trimmed || null;
}

export async function renameVoice(part: Part, n: string, name: string | null): Promise<void> {
  await ask(`${where(part)}/${encodeURIComponent(n)}${query(part)}`, json("PUT", { name: cleanName(name) }));
}

/** Someone said no: the labels of this part are removed, and it is never told apart again. */
export async function withdrawVoices(part: Part): Promise<void> {
  await ask(where(part) + query(part), { method: "DELETE" });
}
