// The line a meeting's page shows while its bot waits in the meeting's waiting room.
"use client";

import { useEffect, useState } from "react";
import { parseUTCTimestamp } from "@/lib/utils";
import type { MeetingStatus, StatusTransition } from "@/types/vexa";

export const AT_THE_DOOR_TEXT = "The bot is at the door. Let it in from the meeting";

/** When the bot reached the waiting room: the last move into it, or `fallback` when the meeting has none. */
export function waitingSince(transitions: StatusTransition[] | undefined, fallback?: string): string | undefined {
  for (const move of [...(transitions ?? [])].reverse()) {
    if (move.to === "awaiting_admission") return move.timestamp;
  }
  return fallback;
}

/** `45 s`, `3 min 07 s`. */
export function formatWaited(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return minutes > 0 ? `${minutes} min ${String(rest).padStart(2, "0")} s` : `${rest} s`;
}

interface AtTheDoorProps {
  status: MeetingStatus;
  since?: string;
  /** A fixed clock; without it the line counts on by itself every second. */
  now?: number;
}

export function AtTheDoor({ status, since, now }: AtTheDoorProps) {
  const waiting = status === "awaiting_admission";
  const [clock, setClock] = useState(() => now ?? Date.now());

  useEffect(() => {
    if (!waiting || now !== undefined) return;
    setClock(Date.now());
    const tick = setInterval(() => setClock(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [waiting, now]);

  if (!waiting) return null;
  const start = since ? parseUTCTimestamp(since).getTime() : Number.NaN;
  const waited = Number.isFinite(start) ? formatWaited((now ?? clock) - start) : null;
  return (
    <p role="status" data-testid="at-the-door" className="text-base font-medium">
      {AT_THE_DOOR_TEXT}
      {waited !== null && <span className="text-muted-foreground"> · waiting {waited}</span>}
    </p>
  );
}
