"use client";
/**
 *  ScreenRecording — plays the HLS screen recording of a finished meeting.
 *
 *  It plays NATIVELY in Safari/iOS (`<video src=playlist.m3u8>` — no JS, low battery) and via hls.js
 *  everywhere else.
 */
import { useEffect, useRef } from "react";
import type HlsType from "hls.js"; // TYPE-ONLY (erased at build). hls.js touches `window` at import time,
// so the runtime is dynamically imported inside the client effect below — never during SSR/prerender.

export function ScreenRecording({ recordingId }: { recordingId: number }) {
  const videoRef = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    const url = `/api/recordings/${recordingId}/hls/playlist.m3u8`;
    let hls: HlsType | null = null;
    let cancelled = false;
    if (el.canPlayType("application/vnd.apple.mpegurl")) {
      el.src = url; // native HLS
    } else {
      import("hls.js")
        .then(({ default: Hls }) => {
          if (cancelled) return;
          if (!Hls.isSupported()) { el.src = url; return; }
          hls = new Hls({ enableWorker: true });
          hls.loadSource(url);
          hls.attachMedia(el);
        })
        .catch(() => { el.src = url; });
    }
    return () => { cancelled = true; if (hls) { try { hls.destroy(); } catch { /* noop */ } } };
  }, [recordingId]);

  return <video ref={videoRef} controls preload="metadata" playsInline style={{ width: "100%", maxHeight: "60vh", borderRadius: 10, background: "#000" }} />;
}
