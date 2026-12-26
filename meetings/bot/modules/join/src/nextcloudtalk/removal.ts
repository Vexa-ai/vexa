import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import { redactMeetingUrl } from "../shared/url-redaction";
import { getTalkRoom, TalkRoomState } from "./api";

/** Why the bot is no longer in the call, or null while it still is. */
export function talkRemovalReason(room: TalkRoomState): string | null {
  if (room.status === 404) return "room gone or bot removed from the room";
  if (room.status === 401) return "bot session ended";
  if (room.status !== 200) return null;                  // transient server trouble — keep polling
  if (room.hasCall === false) return "call ended for everyone";
  if ((room.participantFlags ?? 0) === 0) return "bot no longer in the call (removed or disconnected)";
  return null;
}

// An empty room is not a removal: Talk keeps the call running while the bot is in it, and the
// bot's aloneness rule (BOT_ALONE_SILENCE_WINDOW_MS) ends that meeting as left_alone.
export function startNextcloudTalkRemovalMonitor(
  page: Page | null,
  onRemoval?: () => void | Promise<void>,
): () => void {
  if (!page) return () => {};

  let origin: string;
  try { origin = new URL(page.url()).origin; } catch { return () => {}; }

  let stopped = false;
  let strikes = 0;
  // removalReads 2 × 4 s: Talk drops the in-call flags while signaling reconnects.
  const { removalReads, removalGraceMs } = joinPolicy().nextcloud_talk;
  const joinedAtMs = Date.now();

  const triggerRemoval = async (reason: string) => {
    if (stopped) return;
    stopped = true;
    log(`[NextcloudTalk] REMOVAL TRIGGERED (${((Date.now() - joinedAtMs) / 1000).toFixed(1)}s after join): ${reason}`);
    onRemoval && await onRemoval();
  };

  const onNavigated = (frame: any) => {
    if (stopped || frame !== page.mainFrame()) return;
    const url: string = frame.url();
    if (!url || url.startsWith("about:")) return;
    try {
      if (new URL(url).origin !== origin) triggerRemoval(`Navigation away from Nextcloud: ${redactMeetingUrl(url)}`);
    } catch { /* unparsable URL — leave it to the poll */ }
  };
  page.on("framenavigated", onNavigated);

  const poll = async () => {
    if (stopped || page.isClosed()) return;
    if (Date.now() - joinedAtMs >= removalGraceMs) {
      const reason = talkRemovalReason(await getTalkRoom(page).catch(() => ({ status: 0 })));
      strikes = reason ? strikes + 1 : 0;
      if (reason && strikes >= removalReads) { await triggerRemoval(reason); return; }
    }
    if (!stopped) setTimeout(poll, 4000);
  };
  setTimeout(poll, 4000);

  return () => {
    stopped = true;
    page.off("framenavigated", onNavigated);
    log("[NextcloudTalk] Removal monitor stopped");
  };
}
