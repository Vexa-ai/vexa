// Waits until a Nextcloud Talk call admits the bot: answers the device dialog and reports the lobby.
import { Page } from "playwright";
import { log, joinPolicy, callAwaitingAdmissionCallback } from "../_host";
import { BotConfig } from "../_host";
import { checkEscalation, triggerEscalation, getEscalationExtensionMs } from "../shared/escalation";
import { AdmissionError } from "../shared/admission";
import { getTalkRoom, inLobby, TalkRoomState } from "./api";
import {
  talkJoinCallSelectors,
  talkDialogJoinSelectors,
  talkDialogToggleSelector,
  talkMicOnIconSelector,
  talkCameraOnIconSelector,
  talkAudioControlSelector,
  talkVideoControlSelector,
  talkLeaveCallSelectors,
} from "./selectors";

async function isInCallView(page: Page): Promise<boolean> {
  return await page.evaluate((sels: string[]) => sels.some((s) => !!document.querySelector(s)),
    talkLeaveCallSelectors).catch(() => false);
}

/** Answer the device dialog with mic (unless `keepMic`) and camera off, or press "Join call" when `pressJoin`. */
async function stepJoinUi(page: Page, pressJoin: boolean, keepMic: boolean): Promise<"dialog" | "join" | "none"> {
  return await page.evaluate(({ dialogSels, joinSels, toggles, micOn, camOn, pressJoin, keepMic }) => {
    const first = (sels: string[]) => {
      for (const s of sels) { const el = document.querySelector(s) as HTMLButtonElement | null; if (el) return el; }
      return null;
    };
    const dialogJoin = first(dialogSels);
    if (dialogJoin) {
      document.querySelectorAll<HTMLElement>(toggles).forEach((b) => {
        if ((!keepMic && b.querySelector(micOn)) || b.querySelector(camOn)) b.click();
      });
      dialogJoin.click();
      return "dialog";
    }
    const join = first(joinSels);
    if (pressJoin && join && !join.disabled) { join.click(); return "join"; }
    return "none";
  }, { dialogSels: talkDialogJoinSelectors, joinSels: talkJoinCallSelectors, toggles: talkDialogToggleSelector,
       micOn: talkMicOnIconSelector, camOn: talkCameraOnIconSelector, pressJoin, keepMic })
    .catch(() => "none" as const);
}

/** Backstop for a join that skipped the dialog. */
async function ensureLocalMediaOff(page: Page, keepMic: boolean): Promise<string[]> {
  return await page.evaluate(({ audio, video, micOn, camOn, keepMic }) => {
    const switched: string[] = [];
    const a = document.querySelector(audio) as HTMLElement | null;
    if (!keepMic && a && a.querySelector(micOn)) { a.click(); switched.push("mic"); }
    const v = document.querySelector(video) as HTMLElement | null;
    if (v && v.querySelector(camOn)) { v.click(); switched.push("camera"); }
    return switched;
  }, { audio: talkAudioControlSelector, video: talkVideoControlSelector, micOn: talkMicOnIconSelector,
       camOn: talkCameraOnIconSelector, keepMic })
    .catch(() => [] as string[]);
}

const inCall = (room: TalkRoomState) => room.status === 200 && (room.participantFlags ?? 0) > 0;

export async function waitForNextcloudTalkMeetingAdmission(
  page: Page,
  timeoutMs: number,
  botConfig: BotConfig,
): Promise<boolean> {
  if (!page) throw new Error("[NextcloudTalk] Page required for admission check");

  const startTime = Date.now();
  const pollInterval = joinPolicy().nextcloud_talk.admissionPollMs;
  let unknownStateDuration = 0;
  let reportedLobby = false;
  let polls = 0;
  const effectiveTimeout = () => timeoutMs + getEscalationExtensionMs();
  const keepMic = !!(botConfig as any).voiceAgentEnabled;

  while (Date.now() - startTime < effectiveTimeout()) {
    const room: TalkRoomState = await getTalkRoom(page).catch(() => ({ status: 0 }));
    if (inCall(room) && await isInCallView(page)) {
      const switched = await ensureLocalMediaOff(page, keepMic);
      log(`[NextcloudTalk] Bot admitted — in the call (participantFlags=${room.participantFlags}, ` +
        `switched off in call: ${switched.join(", ") || "nothing"})`);
      return true;
    }
    if (room.status === 404) {
      throw new AdmissionError("join_failure",
        "[NextcloudTalk] Room not found or the bot account is not a member");
    }

    const lobby = room.status === 200 && inLobby(room);
    if (lobby && !reportedLobby) {
      reportedLobby = true;
      log("[NextcloudTalk] Bot is in the lobby — waiting for a moderator");
      try { await callAwaitingAdmissionCallback(botConfig); } catch (e: any) {
        log(`[NextcloudTalk] Warning: awaiting_admission callback failed: ${e.message}`);
      }
    }

    // Re-press every 3rd poll: Talk swallows a click fired before its store is ready.
    const running = room.status === 200 && room.hasCall === true;
    const did = await stepJoinUi(page, running && !lobby && polls % 3 === 0, keepMic);
    if (did !== "none") log(`[NextcloudTalk] Join UI step: ${did}`);
    polls++;

    if (lobby || (room.status === 200 && !room.hasCall)) unknownStateDuration = 0;
    else unknownStateDuration += pollInterval;

    const escalation = checkEscalation(Date.now() - startTime, timeoutMs, unknownStateDuration);
    if (escalation) await triggerEscalation(botConfig, escalation.reason);

    await page.waitForTimeout(pollInterval);
  }

  throw new AdmissionError("lobby_timeout",
    `[NextcloudTalk] Bot not in the call within ${effectiveTimeout()}ms (lobby, or no call running)`);
}
