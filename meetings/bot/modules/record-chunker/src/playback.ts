/**
 * Is the page still playing its audio, and can it be made to play again?
 *
 * WebRTC audio is decoded only as fast as an element plays it out. When the output device fails, every
 * playing element stops with an error, and a tap on its stream reads silence from then on, whatever audio
 * context it uses.
 */

/** The page's elements that play a live audio stream. */
function liveAudioElements(): HTMLMediaElement[] {
  return (Array.from(document.querySelectorAll("audio, video")) as HTMLMediaElement[]).filter((el) => {
    const s = el.srcObject;
    return s instanceof MediaStream && s.getAudioTracks().some((t) => t.readyState === "live");
  });
}

/** Whether the page's remote audio is dead at the source: an element failed and none plays. */
export function playbackFailed(): boolean {
  const els = liveAudioElements();
  const plays = (el: HTMLMediaElement) => !el.error && !el.paused && !notHeardYet(el);
  return els.some((el) => el.error || notHeardYet(el)) && !els.some(plays);
}

/** Elements started again. load() clears the error at once, long before a dead device fails them
 *  again, so an element counts as playing only when its clock has moved. */
const startedAgain = new WeakSet<HTMLMediaElement>();
function notHeardYet(el: HTMLMediaElement): boolean {
  if (!startedAgain.has(el)) return false;
  if (el.error || el.paused || !(el.currentTime > 0)) return true;
  startedAgain.delete(el);
  return false;
}

/** Start the failed elements again. True once remote audio is playing (or none had failed). */
export async function revivePlayback(timeoutMs = 1500): Promise<boolean> {
  if (!playbackFailed()) return true;
  for (const el of liveAudioElements()) {
    if (!el.error && !(startedAgain.has(el) && el.paused)) continue;
    startedAgain.add(el);
    try { el.load(); el.play()?.catch?.(() => { /* checked below */ }); } catch { /* checked below */ }
  }
  for (const until = Date.now() + timeoutMs; Date.now() < until;) {
    await new Promise((r) => setTimeout(r, 100));
    if (!playbackFailed()) return true;
  }
  return false;
}
