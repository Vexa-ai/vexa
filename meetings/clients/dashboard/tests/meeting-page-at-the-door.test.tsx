import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { BotStatusIndicator } from "@/components/meetings/bot-status-indicator";
import type { MeetingStatus } from "@/types/vexa";

const LINE = "The bot is at the door. Let it in from the meeting";
const SINCE = "2026-07-28T10:00:20.000Z";

const page = (status: MeetingStatus) => renderToStaticMarkup(createElement(BotStatusIndicator, {
  status, platform: "google_meet", meetingId: "abc-defg-hij", createdAt: SINCE, updatedAt: SINCE, waitingSince: SINCE,
}));

it("the meeting's page says the bot is at the door while it waits, with the time it has waited", () => {
  expect(page("awaiting_admission")).toContain(LINE);
  expect(page("awaiting_admission")).toMatch(/waiting \d+( min \d{2})? s/);
});

it.each(["joining", "active", "completed", "failed"] as MeetingStatus[])("the line is gone when the meeting is %s", (status) => {
  expect(page(status)).not.toContain(LINE);
});
