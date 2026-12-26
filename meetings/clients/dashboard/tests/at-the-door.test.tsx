import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AT_THE_DOOR_TEXT, AtTheDoor, formatWaited, waitingSince } from "@/components/meetings/at-the-door";
import type { MeetingStatus } from "@/types/vexa";

const SINCE = "2026-07-28T10:00:20.000Z";
const NOW = Date.parse("2026-07-28T10:03:27.000Z");

describe("the line of a bot at the door", () => {
  it("is shown while the bot waits, with the time it has waited", () => {
    const drawn = renderToStaticMarkup(createElement(AtTheDoor, { status: "awaiting_admission", since: SINCE, now: NOW }));
    expect(drawn).toContain(AT_THE_DOOR_TEXT);
    expect(drawn).toContain("waiting 3 min 07 s");
  });

  it.each(["active", "completed", "failed", "joining", "requested", "needs_human_help"] as MeetingStatus[])(
    "is gone once the meeting is %s", (status) => {
      expect(renderToStaticMarkup(createElement(AtTheDoor, { status, since: SINCE, now: NOW }))).toBe("");
    });

  it("counts from the last move into the waiting room", () => {
    expect(waitingSince([
      { from: "joining", to: "awaiting_admission", timestamp: "2026-07-28T10:00:00.000Z" },
      { from: "awaiting_admission", to: "needs_help", timestamp: "2026-07-28T10:01:00.000Z" },
      { from: "needs_help", to: "awaiting_admission", timestamp: "2026-07-28T10:02:00.000Z" },
    ], "fallback")).toBe("2026-07-28T10:02:00.000Z");
    expect(waitingSince(undefined, "2026-07-28T10:05:00")).toBe("2026-07-28T10:05:00");
  });

  it("writes the time plainly", () => {
    expect(formatWaited(45_400)).toBe("45 s");
    expect(formatWaited(187_000)).toBe("3 min 07 s");
    expect(formatWaited(-5)).toBe("0 s");
  });
});
