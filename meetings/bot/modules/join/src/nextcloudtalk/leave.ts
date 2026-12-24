// Leaves a Nextcloud Talk call through its API, so that no moderator's button is touched.
import { Page } from "playwright";
import { log, logJSON, callLeaveCallback, stopNextcloudTalkRecording } from "../_host";
import { BotConfig } from "../_host";
import { leaveTalkCall } from "./api";

export async function leaveNextcloudTalkMeeting(
  page: Page | null,
  botConfig?: BotConfig,
  reason: string = "manual_leave",
): Promise<boolean> {
  log(`[NextcloudTalk] Leaving call (reason: ${reason})`);

  if (botConfig) {
    try {
      await callLeaveCallback(botConfig, reason);
    } catch (callbackError: any) {
      logJSON({
        level: "warn",
        msg: "[NextcloudTalk] Leave callback failed; continuing with leave attempt",
        error_message: callbackError?.message,
        leave_reason: reason,
      });
    }
  }

  // The API leave, not the button: it works in every UI language and never touches the
  // moderator's "end call for everyone".
  if (page && !page.isClosed()) {
    const status = await leaveTalkCall(page).catch(() => 0);
    log(`[NextcloudTalk] Leave call via API: HTTP ${status}`);
  }

  try {
    await stopNextcloudTalkRecording(page ?? undefined, botConfig);
  } catch (e: any) {
    logJSON({ level: "error", msg: "[NextcloudTalk] Error stopping recording during leave", error_message: e?.message, leave_reason: reason });
  }
  return true;
}
