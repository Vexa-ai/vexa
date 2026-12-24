"use client";

import { useEffect, useRef } from "react";
import type { Track } from "livekit-client";
import { cn } from "@/lib/utils";

/** A camera or a shared screen. Your own camera is shown mirrored, as you expect to see yourself. */
export function Picture({ track, mirrored = false, whole = false }: { track: Track; mirrored?: boolean; whole?: boolean }) {
  const element = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const video = element.current;
    if (!video) return;
    track.attach(video);
    return () => {
      track.detach(video);
    };
  }, [track]);
  return (
    <video
      ref={element} autoPlay playsInline muted
      className={cn("size-full", whole ? "object-contain" : "object-cover", mirrored && "-scale-x-100")}
    />
  );
}

export function Sound({ track }: { track: Track }) {
  const element = useRef<HTMLAudioElement>(null);
  useEffect(() => {
    const audio = element.current;
    if (!audio) return;
    track.attach(audio);
    return () => {
      track.detach(audio);
    };
  }, [track]);
  return <audio ref={element} autoPlay />;
}
