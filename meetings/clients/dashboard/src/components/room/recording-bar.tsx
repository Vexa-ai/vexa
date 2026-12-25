"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { isOpen, stopRecording, useRoomRecording } from "@/lib/room/recorder";

/** On every other page: this device still records the room. */
export function RecordingBar() {
  const phase = useRoomRecording((state) => state.phase);
  const pathname = usePathname();
  if (!isOpen(phase) || pathname === "/room") return null;
  const listening = phase === "starting" || phase === "recording";

  return (
    <div role="status" className="flex shrink-0 items-center gap-3 bg-red-600 px-4 py-2 text-sm font-medium text-white">
      {listening && <span className="h-2.5 w-2.5 rounded-full bg-white motion-safe:animate-pulse" />}
      <span className="flex-1">
        {phase === "paused" ? "Room recording paused" : phase === "finishing" ? "Writing down the end of the room recording" : "This device is recording the room"}
        <span className="ml-2 rounded border border-white/70 px-1 text-[10px] uppercase">Beta</span>
      </span>
      <Link href="/room" className="py-1 underline">Open</Link>
      {phase !== "finishing" && <button onClick={() => void stopRecording()} className="py-1 underline">Stop</button>}
    </div>
  );
}
