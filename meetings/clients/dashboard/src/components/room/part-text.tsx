"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRuntimeConfig } from "@/hooks/use-runtime-config";
import { useLiveTranscripts } from "@/hooks/use-live-transcripts";
import { vexaAPI, type TranscriptGap } from "@/lib/api";
import { useRoomRecording } from "@/lib/room/recorder";
import type { Note } from "@/lib/room/sender";
import { useMeetingsStore } from "@/stores/meetings-store";
import { labelOf, MAX_NAME, renameVoice, switchIsOn, tellVoicesApart, type Voices } from "@/lib/room/voices";
import type { TranscriptSegment } from "@/types/vexa";

function Lines({ lines, voices = null }: { lines: TranscriptSegment[]; voices?: Voices | null }) {
  return lines.map((line) => {
    const label = labelOf(line, voices);
    return (
      <p key={line.segment_id ?? line.absolute_start_time} className={line.completed === false ? "text-muted-foreground" : undefined}>
        <time className="mr-2 text-xs tabular-nums text-muted-foreground">
          {new Date(line.absolute_start_time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
        </time>
        {label && <strong className="mr-1.5 font-semibold">{label}:</strong>}
        {line.text}
      </p>
    );
  });
}

/** A name for each voice of this part, for this part only. */
function VoiceNames({ note, voices, onChange }: {
  note: Note; voices: Extract<Voices, { state: "done" }>; onChange: (voices: Voices) => void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const numbers = Array.from({ length: voices.count }, (_, i) => String(i + 1));
  const save = async (n: string, name: string | null) => {
    setProblem(null);
    try {
      await renameVoice(note, n, name);
      const names = { ...voices.names };
      const clean = (name ?? "").trim();
      if (clean) names[n] = clean; else delete names[n];
      onChange({ ...voices, names });
      setEditing(null);
    } catch {
      setProblem("The name was not saved. Try again.");
    }
  };
  return (
    <section aria-label="Voices" className="space-y-2 rounded-lg border p-3 text-sm">
      <p className="text-muted-foreground">
        Voices told apart by Vexa, for this recording only. They can be mixed up. Tap one to give it a name.
      </p>
      <ul className="flex flex-wrap gap-2">
        {numbers.map((n) => {
          const name = voices.names[n] ?? `Voice ${n}`;
          return editing === n ? (
            <li key={n} className="flex w-full gap-2">
              <input
                autoFocus aria-label={`Name for voice ${n}`} maxLength={MAX_NAME} value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => { if (event.key === "Enter") void save(n, draft); }}
                className="min-w-0 flex-1 rounded-md border bg-background px-3 py-2 text-base"
              />
              <button onClick={() => void save(n, draft)} className="rounded-md border px-3 py-2">Save</button>
              {voices.names[n] && <button onClick={() => void save(n, null)} className="rounded-md border px-3 py-2">Voice {n}</button>}
            </li>
          ) : (
            <li key={n}>
              <button onClick={() => { setEditing(n); setDraft(voices.names[n] ?? ""); }} className="rounded-full border px-3 py-1.5">
                {name}
              </button>
            </li>
          );
        })}
      </ul>
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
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

/** A part that ended: its text, asked for until the last words are in it; then its voices, when switched on. */
export function EndedPart({ note }: { note: Note }) {
  const voicesHere = useRuntimeConfig().config?.roomVoices === true;
  const [lines, setLines] = useState<TranscriptSegment[]>([]);
  const [gaps, setGaps] = useState<TranscriptGap[]>([]);
  const [status, setStatus] = useState("");
  const [voices, setVoices] = useState<Voices | null>(null);
  const withdrawn = useRoomRecording((state) => state.voicesWithdrawn);
  const asked = useRef(false);
  const read = useCallback(async () => {
    const { meeting, segments, gaps } = await vexaAPI.getMeetingWithTranscripts("voice_note", note.nativeId, note.id, true);
    setLines(segments);
    setGaps(gaps);
    setStatus(meeting.status);
    return { status: meeting.status, count: segments.length };
  }, [note]);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let left = false;
    const ask = async () => {
      let ended = false;
      try {
        const { status, count } = await read();
        if (left) return;
        ended = ["completed", "failed"].includes(status);
        // Voices are told apart once, after the end, from the whole of the part.
        if (status === "completed" && count && voicesHere && switchIsOn() && !asked.current) {
          asked.current = true;
          setVoices({ state: "working" });
          const told = await tellVoicesApart(note);
          if (left) return;
          // The names come with the labelled lines, never before them.
          if (told.state === "done") await read().catch(() => {});
          if (left) return;
          setVoices(told);
        }
      } catch { /* ask again */ }
      if (!ended && !left) timer = setTimeout(ask, ASK_MS);
    };
    void ask();
    return () => { left = true; clearTimeout(timer); };
  }, [note, read, voicesHere]);
  // A name changes the lines on the server: read them again.
  const named = (next: Voices) => { setVoices(next); void read().catch(() => {}); };
  const time = (at?: string | null) => (at ? new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "?");
  const shown = withdrawn ? null : voices;
  return (
    <>
      {shown?.state === "done" && shown.count > 0 && <VoiceNames note={note} voices={shown} onChange={named} />}
      {shown?.state === "working" && <p className="text-sm text-muted-foreground">Telling the voices apart…</p>}
      {shown?.state === "none" && shown.why && <p className="text-sm text-muted-foreground">{shown.why}</p>}
      <Lines lines={lines} voices={shown} />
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
