import { describe, expect, it } from "vitest";
import { meetingTarget, parseMeetingInput, pickerPlatform } from "@/lib/parse-meeting-input";

// A meeting link on a host the parser does not know: it guesses a platform and asks the person to pick.
const UNKNOWN = "https://meet.example.org/join/96000000084?passcode=example-pass";

describe("where the join window sends a bot", () => {
  it("goes to the platform picked for a link the parser did not recognise, with its passcode", () => {
    const parsed = parseMeetingInput(UNKNOWN)!;
    expect(parsed.platformNeeded).toBe(true);
    expect(meetingTarget(parsed, "teams", "")).toEqual({ platform: "teams", passcode: "example-pass" });
    expect(meetingTarget(parsed, "zoom", "")).toEqual({ platform: "zoom", passcode: "example-pass" });
  });

  it("takes a typed passcode when the link has none", () => {
    const parsed = parseMeetingInput("https://meet.example.org/join/96000000084")!;
    expect(meetingTarget(parsed, "teams", " typed-pass ")).toEqual({ platform: "teams", passcode: "typed-pass" });
  });

  it("keeps the platform of a recognised link", () => {
    const parsed = parseMeetingInput("https://zoom.us/j/85000000071?pwd=secret")!;
    expect(meetingTarget(parsed, "google_meet", "")).toEqual({ platform: "zoom", passcode: "secret" });
  });

  it("sends no passcode to Google Meet", () => {
    const parsed = parseMeetingInput(UNKNOWN)!;
    expect(meetingTarget(parsed, "google_meet", "")).toEqual({ platform: "google_meet", passcode: undefined });
  });
});

describe("the platform picker as the link is edited", () => {
  it("keeps the person's pick while the same unrecognised link is edited", () => {
    const first = parseMeetingInput("https://meet.example.org/join/96000000084")!;
    const edited = parseMeetingInput(UNKNOWN)!;
    expect(pickerPlatform(first, edited, "teams")).toBe("teams");
  });

  it("starts from the parser's guess for a new link or another host", () => {
    const edited = parseMeetingInput(UNKNOWN)!;
    expect(pickerPlatform(null, edited, "teams")).toBe("google_meet");
    expect(pickerPlatform(parseMeetingInput("https://conference.example.net/join/96000000084")!, edited, "teams")).toBe("google_meet");
  });

  it("follows a link the parser recognises", () => {
    expect(pickerPlatform(null, parseMeetingInput("https://zoom.us/j/85000000071")!, "teams")).toBe("zoom");
  });
});
