"use client";

import { useEffect, useState } from "react";
import { useLiveTranscripts } from "@/hooks/use-live-transcripts";
import { vexaAPI, type TranscriptGap } from "@/lib/api";
import { useRoomRecording } from "@/lib/room/recorder";
import type { Note } from "@/lib/room/sender";
import { useMeetingsStore } from "@/stores/meetings-store";
import type { TranscriptSegment } from "@/types/vexa";

function Lines({ lines }: { lines: TranscriptSegment[] }) {
  return lines.map((line) => (
    <p key={line.segment_id ?? line.absolute_start_time} className={line.completed === false ? "text-muted-foreground" : undefined}>
      <time className="mr-2 text-xs tabular-nums text-muted-foreground">
        {new Date(line.absolute_start_time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
      </time>
      {line.text}
    </p>
  ));
}

/** So many seconds of speech and no new text: more than any delay of a working service. */
const NO_TEXT_SEC = 45;

/** The part being recorded: its text as it comes. */
export function LivePart({ note }: { note: Note }) {
  const lines = useMeetingsStore((state) => state.transcripts);
  // Before the hook below fills it: the store holds the text of one meeting.
  useEffect(() => useMeetingsStore.getState().clearCurrentMeeting(), []);
  useLiveTranscripts({ platform: "voice_note", nativeId: note.nativeId, meetingId: note.id, isActive: true });
  const loudSec = useRoomRecording((state) => state.loudSec);
  const written = lines.map((line) => line.text).join().length;
  const [last, setLast] = useState({ written, loudSec });
  if (last.written !== written) setLast({ written, loudSec });
  return (
    <>
      <Lines lines={lines} />
      {last.written === written && loudSec - last.loudSec > NO_TEXT_SEC && (
        <p role="alert" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm">
          This phone hears sound, but no new text has come for a while. Take notes until it does.
        </p>
      )}
    </>
  );
}

const ASK_MS = 3_000;

/** A part that ended: its text, asked for until the last words are in it. */
export function EndedPart({ note }: { note: Note }) {
  const [lines, setLines] = useState<TranscriptSegment[]>([]);
  const [gaps, setGaps] = useState<TranscriptGap[]>([]);
  const [status, setStatus] = useState("");
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let left = false;
    const ask = async () => {
      let ended = false;
      try {
        const { meeting, segments, gaps } = await vexaAPI.getMeetingWithTranscripts("voice_note", note.nativeId, note.id, true);
        if (left) return;
        setLines(segments);
        setGaps(gaps);
        setStatus(meeting.status);
        ended = ["completed", "failed"].includes(meeting.status);
      } catch { /* ask again */ }
      if (!ended && !left) timer = setTimeout(ask, ASK_MS);
    };
    void ask();
    return () => { left = true; clearTimeout(timer); };
  }, [note]);
  const time = (at?: string | null) => (at ? new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "?");
  return (
    <>
      <Lines lines={lines} />
      {status === "failed" && (
        <p role="alert" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm">
          Vexa broke off while it wrote this part down. Check whether words are missing here.
        </p>
      )}
      {status === "completed" && !lines.length && !gaps.length && (
        <p className="text-sm text-muted-foreground">Nothing was written down in this part.</p>
      )}
      {gaps.length > 0 && (
        <div role="alert" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm">
          <p>Heard, but Vexa could not write it down:</p>
          <ul>{gaps.map((gap, i) => <li key={i}>{time(gap.absolute_start_time)} to {time(gap.absolute_end_time)}</li>)}</ul>
        </div>
      )}
    </>
  );
}
