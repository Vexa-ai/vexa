/**
 * In the page, Zoom and Jitsi: who is in the room, silent people included, for a deployment that keeps it. The
 * Google Meet and Teams watchers report their own rosters.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export function startRosterWatch({ isZoom, botName }: { isZoom: boolean; botName?: string }): void {
  const w = (globalThis as any) as Record<string, any>;
  if (w.__vexaRosterTimer) return;
  const names = (): string[] => (isZoom
    ? (w.__vexaZoomSpeakers?.getState?.().tiles ?? []).map((t: { name: string }) => t.name).filter((n: string) => n !== botName)
    : w.__vexaJitsiSpeakers?.getRoster?.() ?? []);
  const report = () => { try { for (const n of names()) void w.__vexaParticipantSeen?.(n); } catch { /* never breaks capture */ } };
  w.__vexaRosterTimer = (globalThis as any).setInterval(report, 10_000);
  report();
}
