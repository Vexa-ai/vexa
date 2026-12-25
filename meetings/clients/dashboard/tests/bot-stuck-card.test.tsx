import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

// A server render runs no effect, so the card's timer is stood in for: the first boolean state the card
// holds (whether its time ran out) starts as true, and the seconds it counts start at 31.
const clock = vi.hoisted(() => ({ falses: 0 }));
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof import("react")>();
  return {
    ...react,
    useState: (initial: unknown) => {
      if (initial === false) return [clock.falses++ === 0, () => {}];
      if (initial === 0) return [31, () => {}];
      return [initial, () => {}];
    },
  };
});
vi.mock("@/lib/api", () => ({ vexaAPI: {} }));

import { BotStatusIndicator } from "@/components/meetings/bot-status-indicator";

const card = (status: "requested" | "joining") =>
  renderToStaticMarkup(createElement(BotStatusIndicator, {
    status, platform: "google_meet", meetingId: "abc-defg-hij", createdAt: "2026-01-01T10:00:00Z",
  }));

describe("a bot that has been starting or joining too long", () => {
  beforeEach(() => { clock.falses = 0; });

  it("is shown with Stop, and says only how long it has been starting", () => {
    const html = card("requested");
    expect(html).toContain("Bot Still Starting");
    expect(html).toContain("The bot has been starting for 31 seconds.");
    expect(html).toContain("Stop Bot");
    expect(html).not.toContain("never started");
  });

  it("is shown while joining, and claims no lost connection", () => {
    const html = card("joining");
    expect(html).toContain("Bot Still Joining");
    expect(html).toContain("The bot has been trying to join for 31 seconds.");
    expect(html).not.toContain("connection was lost");
  });
});
