"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Mic, Pause, Play, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { EndedPart, LivePart } from "@/components/room/part-text";
import {
  clearTrace, deleteRefused, discardUnsent, newRecording, pauseRecording, readTrace, refuseRecording, resumeRecording,
  startRecording, stopRecording,
  useRoomRecording, withdrawAllVoices, type RoomRecording, type Trace,
} from "@/lib/room/recorder";
import { useRuntimeConfig } from "@/hooks/use-runtime-config";
import { CONFIRMATION, readSwitch, setSwitch } from "@/lib/room/voices";
import { BetaMark } from "@/components/ui/beta-mark";
import { useAuthStore } from "@/stores/auth-store";

const time = (at: number) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const clock = (sec: number) => {
  const [h, m, s] = [sec / 3600, (sec / 60) % 60, sec % 60].map(Math.floor);
  return `${h ? `${h}:` : ""}${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
};

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <div role="alert" className="flex gap-3 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
      <div className="space-y-2">{children}</div>
    </div>
  );
}

/** What everyone in the room is told, to read out or to show. */
function Notice() {
  return (
    <section className="rounded-lg border p-4">
      <h2 className="font-semibold">Tell everyone first</h2>
      <blockquote className="mt-2 border-l-2 pl-3 text-lg">
        &ldquo;I would like this phone to write down what we say, with Vexa, as we talk. The sound goes to a speech
        service. The text is saved in my Vexa account. Is everyone fine with that?&rdquo;
      </blockquote>
      <p className="mt-3 text-sm text-muted-foreground">
        If anyone says no, do not start. If anyone changes their mind, or someone new comes in and does not agree, anyone
        may press &ldquo;Someone said no&rdquo;: one microphone hears everybody, so it ends for all. In
        many places recording people without telling them, or without everyone&apos;s consent, is against the law.
      </p>
    </section>
  );
}

function Ready({ problem }: { problem: string | null }) {
  // Read again once the signed-in person is known: the trace is only shown to its owner.
  const person = useAuthStore((state) => state.user?.id);
  const [seen, setSeen] = useState(false);
  const trace = useMemo<Trace | null>(() => (seen || !person ? null : readTrace()), [seen, person]);
  return (
    <div className="space-y-4">
      {trace && (
        <Warning>
          <p>
            The recording of {time(trace.startedAt)} broke off at {time(trace.at)}: the browser closed this page.
            {trace.waitingSec >= 1 && ` About ${Math.round(trace.waitingSec)} seconds were not sent and are gone.`} What
            was sent is in your <Link href="/meetings" className="underline">meetings</Link>.
          </p>
          <Button size="sm" variant="outline" onClick={() => { clearTrace(); setSeen(true); }}>OK</Button>
        </Warning>
      )}
      {problem && <Warning><p>{problem}</p></Warning>}
      <Notice />
      <Button size="lg" className="h-16 w-full bg-red-600 text-lg text-white hover:bg-red-700" onClick={() => void startRecording()}>
        <Mic className="h-6 w-6" /> Start recording
      </Button>
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
        <li>Put the phone in the middle of the table, plugged in if the meeting is long.</li>
        <li>Keep this page open and in front. A call, another app or a locked screen can stop the microphone.</li>
        <li>
          This is a beta. Words may be missing, most of all when two people talk at once or speak far from the phone.
        </li>
      </ul>
      <SwitchOff />
    </div>
  );
}

function Status({ state }: { state: RoomRecording }) {
  const { phase, hearing, connected, waitingSec, trouble, problem, awake } = state;
  const waiting = Math.round(waitingSec);
  return (
    <div className="space-y-3">
      {phase === "recording" && !hearing && (
        <Warning>
          <p>
            <strong>This phone hears nothing now.</strong> A call or another app may be using the microphone. What is said
            now is not written down.
          </p>
          <Button size="sm" onClick={() => { pauseRecording(); void resumeRecording(); }}>Turn the microphone on again</Button>
        </Warning>
      )}
      {!connected && phase !== "starting" && (phase !== "paused" || waiting > 0) && (
        <Warning>
          <p>
            Not connected to Vexa. {waiting > 0 && `${waiting} seconds wait on this phone and will be sent. `}Do not close
            this page.
          </p>
        </Warning>
      )}
      {trouble && <Warning><p>{trouble}</p></Warning>}
      {problem && <Warning><p>{problem}</p></Warning>}
      {phase === "recording" && !awake && (
        <p className="text-sm text-muted-foreground">This browser may let the screen lock. Set the phone not to lock during the meeting.</p>
      )}
    </div>
  );
}

function Recording({ state }: { state: RoomRecording }) {
  const { phase, level, heardSec, waitingSec, startedAt } = state;
  const listening = phase === "recording" || phase === "starting";
  return (
    <div className="space-y-3">
      <section className={`sticky top-0 z-10 rounded-lg p-4 text-white ${listening ? "bg-red-600" : "bg-neutral-600"}`}>
        <div className="flex items-center gap-3" role="status">
          {listening && <span className="h-3 w-3 rounded-full bg-white motion-safe:animate-pulse" />}
          <span className="flex-1 text-xl font-semibold">
            {{ starting: "Starting", recording: "Recording this room", paused: "Paused", finishing: "Writing down the last words" }[phase as string]}
          </span>
          <span className="tabular-nums">{clock(heardSec)}</span>
        </div>
        <div className="mt-3 h-1.5 overflow-hidden rounded bg-white/25">
          <div className="h-full bg-white" style={{ width: `${Math.min(100, level * 400)}%` }} />
        </div>
        <p className="mt-2 text-sm">
          Started at {time(startedAt)}. Vexa writes down what is said here. To object, press &ldquo;Someone said no&rdquo;.
        </p>
      </section>
      <div className="flex gap-3">
        {phase === "recording" && (
          <Button size="lg" variant="outline" className="h-14 flex-1" onClick={() => pauseRecording()}><Pause /> Pause</Button>
        )}
        {phase === "paused" && (
          <Button size="lg" variant="outline" className="h-14 flex-1" onClick={() => void resumeRecording()}><Play /> Resume</Button>
        )}
        {(phase === "recording" || phase === "paused") && (
          <Button size="lg" className="h-14 flex-1" onClick={() => void stopRecording()}><Square /> Stop</Button>
        )}
        {phase === "starting" && (
          <Button size="lg" variant="outline" className="h-14 flex-1" onClick={() => discardUnsent()}>Cancel</Button>
        )}
        {phase === "finishing" && (
          <Button size="lg" variant="outline" className="h-14 flex-1" onClick={() => discardUnsent()}>
            {waitingSec >= 1 ? `Do not send the last ${Math.round(waitingSec)} seconds` : "Do not wait"}
          </Button>
        )}
      </div>
      {phase === "finishing" && (
        <p className="text-sm text-muted-foreground">
          The microphone is off. Keep this page open: this takes a few seconds, or about six minutes when something broke
          off in Vexa, because the last words are then sent again.
        </p>
      )}
      {phase !== "starting" && (
        <Button size="lg" variant="outline" className="h-12 w-full" onClick={refuseRecording}>Someone said no</Button>
      )}
      <Status state={state} />
    </div>
  );
}

/** After "Someone said no". */
function Refused({ refused, deleteLater, problem }: Pick<RoomRecording, "refused" | "deleteLater"> & { problem: string | null }) {
  return (
    <section className="space-y-3 rounded-lg border p-4" role="status">
      <h2 className="font-semibold">Recording ended: someone said no</h2>
      <p className="text-sm">
        The microphone is off, and sound that was still on this phone is thrown away. The last words that had already
        reached Vexa may still be written down: only deleting removes them.
      </p>
      {problem && <p className="text-sm">{problem}</p>}
      {refused === "deleted" && !deleteLater && <p className="text-sm font-medium">What was written down is deleted.</p>}
      {refused === "deleted" && deleteLater && (
        <p className="text-sm font-medium">Vexa deletes what was written down as soon as the recording has stopped. You can close this page.</p>
      )}
      {refused === "deleting" && <p className="text-sm font-medium">Deleting. Keep this page open until it says it is done.</p>}
      {refused === "failed" && (
        <Warning><p>Not everything is deleted yet. Try again, or delete it in your <Link href="/meetings" className="underline">meetings</Link>.</p></Warning>
      )}
      {(refused === "kept" || refused === "failed") && (
        <Button size="lg" variant="destructive" className="h-14 w-full" onClick={() => void deleteRefused()}>
          Delete what was written down
        </Button>
      )}
    </section>
  );
}

function Missed({ missed, unconfirmedSec }: Pick<RoomRecording, "missed" | "unconfirmedSec">) {
  const unconfirmed = Math.round(unconfirmedSec);
  if (!missed.length && !unconfirmed) return null;
  return (
    <Warning>
      {missed.length > 0 && (
        <>
          <p>Not written down, because this phone did not hear it or could not keep it:</p>
          <ul>{missed.map(({ from, to }) => <li key={from}>{time(from)} to {time(to)}</li>)}</ul>
        </>
      )}
      {unconfirmed > 0 && <p>The last {unconfirmed} seconds may not be written down. Check the end of the text.</p>}
    </Warning>
  );
}

function Text({ state }: { state: RoomRecording }) {
  const { parts, phase } = state;
  const live = phase === "done" ? undefined : parts[parts.length - 1];
  return (
    <section aria-label="Text" className="space-y-2 leading-relaxed">
      <p className="text-sm text-muted-foreground">
        {phase === "done" ? "Words may be missing, most of all where two talked at once." : "Words come as you talk, and the whole text at the end."}
      </p>
      {parts.map((note) => note === live ? <LivePart key={note.id} note={note} /> : <EndedPart key={note.id} note={note} />)}
    </section>
  );
}

/** Off until the person switches it on, having confirmed what the room is told. */
function SwitchOn({ onOn }: { onOn: () => void }) {
  const [agreed, setAgreed] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const turnOn = async () => {
    setProblem(null);
    try {
      if (await setSwitch(true)) onOn();
      else setProblem("Vexa did not switch it on. Try again.");
    } catch {
      setProblem("Vexa did not switch it on. Try again.");
    }
  };
  return (
    <section className="space-y-4 rounded-lg border p-4">
      <h2 className="font-semibold">Switch on recording a room</h2>
      <p className="text-sm">
        This phone&apos;s microphone hears everyone in the room. Vexa writes down what is said, live, and gives the
        whole text when the recording ends. It is off until you switch it on.
      </p>
      <p className="text-sm text-muted-foreground">
        A beta: words may be missing, most of all when two people talk at once or far from the phone.
      </p>
      <label className="flex gap-3 rounded-lg bg-muted p-3 text-sm">
        <input type="checkbox" className="mt-1 h-5 w-5 shrink-0" checked={agreed} onChange={(event) => setAgreed(event.target.checked)} />
        <span className="space-y-2">{CONFIRMATION.map((line) => <span key={line} className="block">{line}</span>)}</span>
      </label>
      {problem && <Warning><p>{problem}</p></Warning>}
      <Button size="lg" className="h-14 w-full" disabled={!agreed} onClick={() => void turnOn()}>Switch on</Button>
    </section>
  );
}

function SwitchOff() {
  const [off, setOff] = useState(false);
  if (off) return <p className="text-sm">Switched off. Open this page again to switch it on.</p>;
  return (
    <button className="text-sm text-muted-foreground underline" onClick={() => void setSwitch(false).then(() => setOff(true), () => {})}>
      Switch recording a room off
    </button>
  );
}

/** After the end: someone does not want their voice told apart. */
function NoVoices({ parts }: Pick<RoomRecording, "parts">) {
  const [state, setState] = useState<"ask" | "working" | "done" | "failed">("ask");
  if (state === "done") return <p className="text-sm" role="status">Voices are no longer told apart in this recording.</p>;
  return (
    <div className="space-y-2">
      <Button
        size="lg" variant="outline" className="h-12 w-full" disabled={state === "working"}
        onClick={() => { setState("working"); void withdrawAllVoices(parts).then((ok) => setState(ok ? "done" : "failed")); }}
      >
        Someone does not want voices told apart
      </Button>
      {state === "failed" && <Warning><p>Not every part took it yet. Try again.</p></Warning>}
    </div>
  );
}

export default function RoomPage() {
  const { config } = useRuntimeConfig();
  const state = useRoomRecording();
  const { phase, parts, problem, missed, unconfirmedSec, refused } = state;
  // Null until read. A recording already open stays shown whatever the switch says.
  const [on, setOn] = useState<boolean | null>(null);
  useEffect(() => {
    let left = false;
    readSwitch().then((value) => { if (!left) setOn(value); }, () => { if (!left) setOn(false); });
    return () => { left = true; };
  }, []);
  return (
    <div className="mx-auto max-w-xl space-y-4">
      <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight">Record a room <BetaMark /></h1>
      {config && !config.roomRecording && phase === "idle" && (
        <p className="text-sm">Recording a room is not switched on in this Vexa. Its operator switches it on.</p>
      )}
      {(!config || config.roomRecording || phase !== "idle") && <>
      {phase === "idle" && on === null && <p className="text-sm text-muted-foreground">Loading…</p>}
      {phase === "idle" && on === false && <SwitchOn onOn={() => setOn(true)} />}
      {phase === "idle" && on === true && <Ready problem={problem} />}
      </>}
      {phase === "done" && refused && (
        <div className="space-y-3">
          <Refused refused={refused} deleteLater={state.deleteLater} problem={problem} />
          {refused !== "deleting" && <Button size="lg" variant="outline" className="h-14 w-full" onClick={newRecording}>New recording</Button>}
        </div>
      )}
      {phase === "done" && !refused && (
        <div className="space-y-3">
          <section className="rounded-lg border p-4">
            <h2 className="font-semibold">Recording ended</h2>
            {problem && <p className="mt-1 text-sm">{problem}</p>}
            <p className="mt-1 text-sm">
              The text is in your meetings:{" "}
              {parts.map((note, i) => (
                <Link key={note.id} href={`/meetings/${note.id}`} className="mr-2 underline">
                  {parts.length > 1 ? `part ${i + 1}` : "open it"}
                </Link>
              ))}
            </p>
          </section>
          {config?.roomVoices && <NoVoices parts={parts} />}
          <Button size="lg" className="h-14 w-full" onClick={newRecording}>New recording</Button>
        </div>
      )}
      {phase !== "idle" && phase !== "done" && <Recording state={state} />}
      {!refused && <Missed missed={missed} unconfirmedSec={unconfirmedSec} />}
      {!refused && parts.length > 0 && <Text state={state} />}
    </div>
  );
}
