"use client";

import { useEffect } from "react";
import { discardUnsent, pauseRecording, useRoomRecording } from "@/lib/room/recorder";

/** A page broke. It may be the one that says that this device records, so the microphone closes. */
export default function PageError({ reset }: { reset: () => void }) {
  const phase = useRoomRecording((state) => state.phase);
  useEffect(() => {
    if (phase === "starting") discardUnsent("The page broke, so nothing is being recorded.");
    else if (phase === "recording") pauseRecording("The page broke, so the recording is paused.");
  }, [phase]);
  return (
    <div role="alert" className="mx-auto max-w-xl space-y-3 p-4">
      <h1 className="text-xl font-semibold">This page broke</h1>
      {phase === "paused" && <p>The recording of the room is paused. The microphone is off.</p>}
      <button onClick={reset} className="rounded-lg border px-4 py-2">Try again</button>
    </div>
  );
}
