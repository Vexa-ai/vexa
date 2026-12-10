import { describe, expect, it } from "vitest";
import { joinBlockerText } from "../meetingModel";

// Gap #10: an LFX-only invite with no Zoom passcode says so on its page ahead of time.
describe("joinBlockerText", () => {
  it("says a passcode is needed for an LFX meeting without one", () => {
    expect(joinBlockerText("passcode_needed")).toMatch(/^Passcode needed/);
  });
  it("is silent when nothing blocks the bot", () => {
    expect(joinBlockerText(undefined)).toBeNull();
  });
  it("still says something for a blocker this client does not know", () => {
    expect(joinBlockerText("something_new")).toContain("something_new");
  });
});
