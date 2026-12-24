import { describe, expect, it } from "vitest";
import { exportToTxt } from "@/lib/export";
import type { Meeting } from "@/types/vexa";

const meeting = (platform: string) => ({
  id: "7", platform, platform_specific_id: "85000000071", status: "completed",
  start_time: null, end_time: null, data: {}, created_at: "2026-01-01T10:00:00Z",
}) as unknown as Meeting;

describe("a TXT export's platform line", () => {
  it.each([
    ["zoom", "Zoom"],
    ["teams", "Microsoft Teams"],
    ["google_meet", "Google Meet"],
    ["jitsi", "Jitsi Meet"],
  ])("names %s as %s", (platform, name) => {
    expect(exportToTxt(meeting(platform), [])).toContain(`Platform: ${name}\n`);
  });

  it("names a platform the dashboard does not know as the API does", () => {
    expect(exportToTxt(meeting("webex"), [])).toContain("Platform: webex\n");
  });
});
