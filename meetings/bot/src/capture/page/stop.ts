/**
 * In the page: stop everything the capture started, whichever lane it was. Each step is best effort; the page may
 * already be closing.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export function stopPageCapture(): void {
  const w = (globalThis as any) as Record<string, any>;
  try { w.__vexaGmeetCapture?.stop?.(); } catch { /* best-effort */ }
  try { w.__vexaGmeetChat?.destroy?.(); w.__vexaGmeetChat = null; } catch { /* best-effort */ }
  try { w.__vexaTeamsChat?.destroy?.(); w.__vexaTeamsChat = null; } catch { /* best-effort */ }
  try { if (w.__vexaTeamsHealthTimer) { (globalThis as any).clearInterval(w.__vexaTeamsHealthTimer); w.__vexaTeamsHealthTimer = null; } } catch { /* */ }
  try { w.__vexaGmeetPeople?.destroy?.(); w.__vexaGmeetPeople = null; } catch { /* best-effort */ }
  try { w.__vexaTeamsSpeakers?.destroy?.(); w.__vexaTeamsSpeakers = null; } catch { /* best-effort */ }
  // destroy() flushes a caption still mid-refinement as stable:false — the meeting's last
  // words survive here or nowhere, which is why the flush lives in the stop path.
  try { w.__vexaTeamsCaptions?.destroy?.(); w.__vexaTeamsCaptions = null; } catch { /* best-effort */ }
  // destroy() flushes a deactivation for every source still active, so the meeting's last turn
  // closes in the tape instead of dangling open — the caption reader's flush, for the same
  // reason: the tail survives here or nowhere.
  try { w.__vexaCsrcPoll?.destroy?.(); w.__vexaCsrcPoll = null; } catch { /* best-effort */ }
  try { w.__vexaCodecWatch?.stop?.(); w.__vexaCodecWatch = null; } catch { /* best-effort */ }
  try { if (w.__vexaRosterTimer) { (globalThis as any).clearInterval(w.__vexaRosterTimer); w.__vexaRosterTimer = null; } } catch { /* */ }
  try { w.__vexaJitsiSpeakers?.destroy?.(); w.__vexaJitsiSpeakers = null; } catch { /* best-effort */ }
  try { w.__vexaJitsiChat?.destroy?.(); w.__vexaJitsiChat = null; } catch { /* best-effort */ }
  try { w.__vexaZoomSpeakers?.destroy?.(); w.__vexaZoomSpeakers = null; } catch { /* best-effort */ }
  try { w.__vexaZoomChat?.destroy?.(); w.__vexaZoomChat = null; } catch { /* best-effort */ }
  try { if (w.__vexaMixRescan) { (globalThis as any).clearInterval(w.__vexaMixRescan); w.__vexaMixRescan = null; } } catch { /* */ }
  try {
    if (w.__vexaTrackCaps) {
      for (const e of w.__vexaTrackCaps.values()) {
        try { if (e?.proc) { e.proc.disconnect(); e.proc.onaudioprocess = null; } e?.src?.disconnect(); } catch { /* */ }
      }
      w.__vexaTrackCaps = null;
    }
  } catch { /* best-effort */ }
  try { w.__vexaTrackCtx?.close?.(); w.__vexaTrackCtx = null; } catch { /* best-effort */ }
  try { if (w.__vexaMixedCapture && typeof w.__vexaMixedCapture.stop === 'function') w.__vexaMixedCapture.stop(); } catch { /* best-effort */ }
  try { w.__vexaMixCtx?.close?.(); } catch { /* best-effort */ }
  try { w.__vexaGmeetSpeakers?.destroy?.(); } catch { /* best-effort */ }
}
