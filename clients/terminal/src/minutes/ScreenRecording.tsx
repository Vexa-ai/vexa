"use client";
/** The screen recording of a finished meeting, as HLS: natively where the browser plays it (Safari,
 *  iOS), through hls.js elsewhere. It has its own controls; the transcript follows the audio player. */
import { useEffect, useRef, useState } from "react";
// Type only: hls.js touches `window` when imported, so it is loaded in the effect, never on the server.
import type HlsType from "hls.js";

export function ScreenRecording({ recordingId }: { recordingId: number }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    setFailed(false);
    const url = `/api/recordings/${recordingId}/hls/playlist.m3u8`;
    let hls: HlsType | null = null;
    let cancelled = false;
    if (el.canPlayType("application/vnd.apple.mpegurl")) {
      el.src = url;
    } else {
      import("hls.js")
        .then(({ default: Hls }) => {
          if (cancelled) return;
          if (!Hls.isSupported()) { setFailed(true); return; }
          hls = new Hls({ startPosition: 0 });
          hls.on(Hls.Events.ERROR, (_e, data) => { if (data.fatal) setFailed(true); });
          hls.loadSource(url);
          hls.attachMedia(el);
        })
        .catch(() => { if (!cancelled) setFailed(true); });
    }
    return () => { cancelled = true; hls?.destroy(); };
  }, [recordingId]);

  return <>
    <video ref={videoRef} aria-label="Screen recording" controls preload="metadata" playsInline hidden={failed}
      className="vx-mc-screen" onError={() => setFailed(true)} />
    {failed && <span role="alert" className="vx-mc-note" data-tone="danger">The screen recording could not be played.</span>}
  </>;
}
