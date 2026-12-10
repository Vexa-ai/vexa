import { describe, expect, it } from "vitest";
import { joinWarningText } from "../meetingModel";

// Gap #10: an LFX-only invite with no Zoom passcode says so on its page ahead of time (the bot still goes).
describe("joinWarningText", () => {
  it("says the Zoom passcode is missing for an LFX meeting without one", () => {
    expect(joinWarningText("passcode_missing")).toMatch(/^No Zoom passcode/);
  });
  it("is silent when there is nothing to fix", () => {
    expect(joinWarningText(undefined)).toBeNull();
  });
  it("still says something for a warning this client does not know", () => {
    expect(joinWarningText("something_new")).toContain("something_new");
  });
});
