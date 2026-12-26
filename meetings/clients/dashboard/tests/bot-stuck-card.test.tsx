import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MeetingData } from "@/types/vexa";

// A server render runs no effect, so the card's clock is stood in for: every count of seconds it holds
// starts at `clock.seconds`, and the first `false` it holds starts as true.
const clock = vi.hoisted(() => ({ seconds: 31, falses: 0 }));
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof import("react")>();
  return {
    ...react,
    useState: (initial: unknown) => {
      if (initial === false) return [clock.falses++ === 0, () => {}];
      if (initial === 0) return [clock.seconds, () => {}];
      if (initial && typeof initial === "object" && "seconds" in initial) return [{ ...initial, seconds: clock.seconds }, () => {}];
      return [initial, () => {}];
    },
  };
});
vi.mock("@/lib/api", () => ({ vexaAPI: {} }));

import { BotStatusIndicator, statusEnteredAt } from "@/components/meetings/bot-status-indicator";

const card = (status: "requested" | "joining") =>
  renderToStaticMarkup(createElement(BotStatusIndicator, {
    status, platform: "google_meet", meetingId: "abc-defg-hij",
  }));

describe("a bot that has been starting or joining too long", () => {
  beforeEach(() => { clock.seconds = 31; clock.falses = 0; });

  it("is shown with Stop, and says only how long it has been starting", () => {
    const html = card("requested");
    expect(html).toContain("Bot Still Starting");
    expect(html).toContain("The bot has been starting for 31 seconds.");
    expect(html).toContain("Stop Bot");
    expect(html).not.toContain("never started");
    expect(html).not.toContain("resource limits");
  });

  it("is shown after a minute of joining, and names no cause", () => {
    clock.seconds = 61;
    const html = card("joining");
    expect(html).toContain("Bot Still Joining");
    expect(html).toContain("The bot has been trying to join for 61 seconds.");
    expect(html).not.toContain("connection was lost");
    expect(html).not.toContain("Google");
  });

  it("is not shown for a bot that has joined for less than a minute, however long it took to start", () => {
    const html = card("joining");
    expect(html).not.toContain("Bot Still Joining");
    expect(html).not.toContain("Stop Bot");
  });
});

describe("the time a bot entered its status", () => {
  const data = (status_transition: MeetingData["status_transition"]) => ({ status_transition }) as MeetingData;

  it("is the row's last transition into it, not when the row was made", () => {
    const history = [
      { from: "completed", to: "requested", timestamp: "2026-01-01T10:00:00Z" },
      { from: "requested", to: "joining", timestamp: "2026-01-04T09:00:00Z" },
    ];
    expect(statusEnteredAt("joining", data(history))).toBe("2026-01-04T09:00:00Z");
  });

  it("is not known while the row's history has not caught up with the status", () => {
    expect(statusEnteredAt("requested", data([{ from: "joining", to: "completed", timestamp: "2026-01-01T10:00:00Z" }]))).toBeUndefined();
    expect(statusEnteredAt("requested", {} as MeetingData)).toBeUndefined();
  });

  it("is what the meeting page gives the card", () => {
    const page = readFileSync(new URL("../src/app/meetings/[id]/page.tsx", import.meta.url), "utf8");
    expect(page).toContain("statusSince={statusEnteredAt(currentMeeting.status, currentMeeting.data)}");
    expect(page).not.toContain("createdAt={currentMeeting.created_at}");
  });
});
