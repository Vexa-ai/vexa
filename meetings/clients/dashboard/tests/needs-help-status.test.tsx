import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

const live = vi.hoisted(() => ({
  activeMeeting: null,
  liveTranscripts: [] as unknown[],
  botStatus: null as string | null,
  clearLiveSession: () => {},
}));

vi.mock("@/stores/live-store", () => ({ useLiveStore: () => live }));
vi.mock("@/hooks/use-vexa-websocket", () => ({
  useVexaWebSocket: () => ({ isConnecting: false, isConnected: true, error: null }),
}));

import { LiveSession } from "@/components/join/live-session";
import { botIsLive, getDetailedStatus, MEETING_STATUS_CONFIG, needsHelp, type MeetingStatus } from "@/types/vexa";

// The API names the state of a bot blocked in a meeting `needs_help`.
const NEEDS_HELP = "needs_help" as MeetingStatus;

describe("a bot that needs help", () => {
  it("is labelled Needs Help with its reason", () => {
    expect(MEETING_STATUS_CONFIG[NEEDS_HELP]?.label).toBe("Needs Help");
    const detail = getDetailedStatus(NEEDS_HELP, { escalation_reason: "A captcha blocks the join" } as never);
    expect(detail.label).toBe("Needs Help");
    expect(detail.description).toBe("A captcha blocks the join");
  });

  it("keeps the join view live, with Stop", () => {
    live.botStatus = "needs_help";
    const html = renderToStaticMarkup(createElement(LiveSession, { platform: "google_meet", nativeId: "abc-defg-hij" }));
    expect(html).toContain("Live Session");
    expect(html).not.toContain("Session Ended");
    expect(html).toContain("Stop Bot");
    expect(html).toContain("Needs Help");
  });
});

describe("the name older rows still carry for a bot that needs help", () => {
  it("reads as Needs Help, live, with Stop", () => {
    const OLDER = "needs_human_help" as MeetingStatus;
    expect(MEETING_STATUS_CONFIG[OLDER]?.label).toBe("Needs Help");
    expect(getDetailedStatus(OLDER).label).toBe("Needs Help");
    live.botStatus = "needs_human_help";
    const html = renderToStaticMarkup(createElement(LiveSession, { platform: "google_meet", nativeId: "abc-defg-hij" }));
    expect(html).toContain("Live Session");
    expect(html).toContain("Stop Bot");
  });
});

describe("the other views of a bot that needs help", () => {
  const read = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

  it("count it as live", () => {
    for (const status of ["needs_help", "needs_human_help"]) {
      expect(needsHelp(status)).toBe(true);
      expect(botIsLive(status)).toBe(true);
    }
    expect(botIsLive("completed")).toBe(false);
  });

  // The meeting page and the admin table cannot be rendered here; their markup is read.
  it("keep the meeting page's live connection open, so the page follows the bot out of it", () => {
    expect(read("app/meetings/[id]/page.tsx")).toMatch(/shouldUseWebSocket =[\s\S]{0,200}needsHelp\(currentMeeting\?\.status\)/);
  });

  it("let the admin table show a status it does not know and stop a bot that needs help", () => {
    const admin = read("app/admin/bots/page.tsx");
    expect(admin).toContain("STATUS_CONFIG[meeting.status] ??");
    expect(admin).toContain("const isActive = botIsLive(meeting.status);");
  });
});
